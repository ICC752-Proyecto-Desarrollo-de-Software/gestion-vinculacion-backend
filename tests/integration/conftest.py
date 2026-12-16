"""Infraestructura común para pruebas de integración sobre PostgreSQL 18 real."""

import asyncio
import os
import re
import subprocess
import sys
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import asyncpg
import httpx
import pytest
from sqlalchemy import URL, make_url, select, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.auth.models.coordinator_model import Coordinator
from app.auth.models.role_model import Role
from app.auth.models.user_model import User
from app.core.config import settings
from app.core.database.session import get_db
from app.main import app
from app.models import Base
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.shared.calendar.services.calendar_service import get_calendar_service
from app.shared.calendar.services.calendar_state_store import calendar_state_store
from app.shared.notifications.services.email_sender_service import get_email_sender
from app.shared.time_utils import SANTIAGO_TZ, resolve_academic_period
from tests.conftest import InMemoryEmailSender
from tests.integration.fakes import FakeCalendarService, FakeFirebaseRegistry

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SAFE_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Etiqueta automáticamente como integration toda prueba dentro de tests/integration."""
    integration_dir = Path(__file__).resolve().parent
    for item in items:
        if integration_dir in item.path.resolve().parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture
def anyio_backend() -> str:
    """Fuerza asyncio como backend de anyio en toda la suite de integración."""
    return "asyncio"


@dataclass(frozen=True)
class _DbTarget:
    """Parámetros resueltos para la base de datos aislada de pruebas."""

    user: str
    password: str
    host: str
    port: int
    database: str

    @property
    def sqlalchemy_url(self) -> URL:
        """Retorna la URL SQLAlchemy + asyncpg de la BD de pruebas."""
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.user,
            password=self.password,
            host=self.host,
            port=self.port,
            database=self.database,
        )


def _resolve_test_db_target() -> _DbTarget:
    """Resuelve y valida que la BD de pruebas esté aislada de la BD de desarrollo."""
    raw_url = os.getenv("TEST_DATABASE_URL")
    if raw_url:
        parsed = make_url(raw_url)
        target = _DbTarget(
            user=parsed.username or settings.POSTGRES_USER,
            password=(
                parsed.password
                if parsed.password is not None
                else settings.POSTGRES_PASSWORD
            ),
            host=parsed.host or settings.POSTGRES_HOST,
            port=int(parsed.port or settings.POSTGRES_PORT),
            database=parsed.database or f"{settings.POSTGRES_DB}_test",
        )
    else:
        target = _DbTarget(
            user=os.getenv("TEST_POSTGRES_USER", settings.POSTGRES_USER),
            password=os.getenv("TEST_POSTGRES_PASSWORD", settings.POSTGRES_PASSWORD),
            host=os.getenv("TEST_POSTGRES_HOST", settings.POSTGRES_HOST),
            port=int(os.getenv("TEST_POSTGRES_PORT", str(settings.POSTGRES_PORT))),
            database=os.getenv("TEST_POSTGRES_DB", f"{settings.POSTGRES_DB}_test"),
        )

    if not _SAFE_DB_NAME_RE.fullmatch(target.database):
        raise RuntimeError(
            f"Nombre inválido para base de datos de pruebas: {target.database!r}"
        )
    if "test" not in target.database.lower() or target.database == settings.POSTGRES_DB:
        raise RuntimeError(
            "Salvaguarda de datos: la BD de pruebas debe contener 'test' en su nombre "
            f"y ser distinta a {settings.POSTGRES_DB!r} (recibido: {target.database!r})."
        )
    return target


async def _ensure_test_database_exists(target: _DbTarget) -> None:
    """Verifica conexión a PostgreSQL y crea la BD aislada de pruebas si aún no existe."""
    try:
        conn = await asyncpg.connect(
            user=target.user,
            password=target.password,
            host=target.host,
            port=target.port,
            database=target.database,
            timeout=3.0,
        )
        await conn.close()
        return
    except asyncpg.InvalidCatalogNameError:
        pass

    conn = await asyncpg.connect(
        user=target.user,
        password=target.password,
        host=target.host,
        port=target.port,
        database="postgres",
        timeout=3.0,
    )
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1",
            target.database,
        )
        if not exists:
            await conn.execute(f'CREATE DATABASE "{target.database}"')
    finally:
        await conn.close()


def _apply_alembic_migrations(target: _DbTarget) -> None:
    """Aplica todas las migraciones Alembic sobre la BD de pruebas."""
    env = {
        **os.environ,
        "POSTGRES_USER": target.user,
        "POSTGRES_PASSWORD": target.password,
        "POSTGRES_HOST": target.host,
        "POSTGRES_PORT": str(target.port),
        "POSTGRES_DB": target.database,
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="session")
def integration_db_url() -> URL:
    """Prepara una vez por sesión la BD aislada de pruebas con Alembic al día."""
    target = _resolve_test_db_target()
    required = os.getenv("INTEGRATION_TESTS_REQUIRED") == "1"

    try:
        asyncio.run(_ensure_test_database_exists(target))
    except (OSError, TimeoutError, asyncpg.PostgresError) as exc:
        message = (
            f"PostgreSQL no disponible para pruebas de integración "
            f"({target.host}:{target.port}/{target.database}): {exc}"
        )
        if required:
            pytest.fail(message)
        pytest.skip(message)

    _apply_alembic_migrations(target)
    return target.sqlalchemy_url


async def _truncate_all_tables(session_maker: async_sessionmaker[AsyncSession]) -> None:
    """Limpia todas las tablas del esquema y reinicia sus secuencias SERIAL."""
    table_names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    if not table_names:
        return
    async with session_maker() as session:
        await session.execute(
            text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE")
        )
        await session.commit()


@pytest.fixture
async def db_session_maker(
    integration_db_url: URL,
) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    """Provee una fábrica de sesiones en el event loop actual y limpia la BD por test."""
    engine = create_async_engine(integration_db_url, poolclass=NullPool)
    session_maker = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    try:
        await _truncate_all_tables(session_maker)
        yield session_maker
    finally:
        try:
            await _truncate_all_tables(session_maker)
        finally:
            await engine.dispose()


def future_monday_window(
    *,
    weeks_ahead: int = 2,
    start_hour: int = 10,
    duration_hours: int = 2,
) -> tuple[datetime, datetime, int, int]:
    """Calcula un lunes futuro en America/Santiago junto a su año y semestre académico."""
    now_local = datetime.now(SANTIAGO_TZ)
    days_until_monday = (7 - now_local.weekday()) % 7 or 7
    target_date = now_local.date() + timedelta(
        days=days_until_monday + 7 * max(weeks_ahead - 1, 0)
    )
    start_dt = datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        start_hour,
        0,
        tzinfo=SANTIAGO_TZ,
    )
    end_dt = start_dt + timedelta(hours=duration_hours)
    year, semester = resolve_academic_period(start_dt)
    return start_dt, end_dt, year, semester


@dataclass
class IntegrationEnv:
    """Contenedor de cliente HTTP y dobles externos para pruebas de integración."""

    client: httpx.AsyncClient
    session_maker: async_sessionmaker[AsyncSession]
    firebase: FakeFirebaseRegistry
    calendar: FakeCalendarService
    email_sender: InMemoryEmailSender

    def auth_headers(self, token: str) -> dict[str, str]:
        """Construye la cabecera Authorization Bearer para el token indicado."""
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def integration_env(
    db_session_maker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[IntegrationEnv]:
    """Configura FastAPI con PostgreSQL real y dobles solo en fronteras externas."""
    firebase = FakeFirebaseRegistry()
    calendar = FakeCalendarService()
    email_sender = InMemoryEmailSender()
    calendar_state_store.clear()

    async def _override_get_db() -> AsyncGenerator[AsyncSession]:
        async with db_session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_calendar_service] = lambda: calendar
    app.dependency_overrides[get_email_sender] = lambda: email_sender

    monkeypatch.setattr(
        "app.auth.guards.auth_guard.verify_firebase_token",
        firebase.verify_token,
    )
    monkeypatch.setattr(
        "app.shared.calendar.routers.calendar_router.SessionLocal",
        db_session_maker,
    )
    monkeypatch.setattr(settings, "COORDINATOR_VALID_EMAIL", "@ufrontera.cl")
    monkeypatch.setattr(settings, "STUDENT_STAFF_VALID_EMAIL", "@ufromail.cl")

    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            yield IntegrationEnv(
                client=client,
                session_maker=db_session_maker,
                firebase=firebase,
                calendar=calendar,
                email_sender=email_sender,
            )
    finally:
        app.dependency_overrides.clear()
        calendar_state_store.clear()


async def seed_base_roles(session: AsyncSession) -> dict[str, Role]:
    """Siembra de forma idempotente los roles base del sistema y sincroniza su secuencia."""
    defaults = [
        {
            "id_role": 1,
            "role_type": "coordinador",
            "role_privileges": {"access": "coordinacion"},
        },
        {
            "id_role": 2,
            "role_type": "laborante",
            "role_privileges": {"access": "laborante"},
        },
        {
            "id_role": 3,
            "role_type": "administrador",
            "role_privileges": {"access": "admin"},
        },
    ]
    roles: dict[str, Role] = {}
    for item in defaults:
        role = await session.scalar(
            select(Role).where(Role.role_type == item["role_type"])
        )
        if role is None:
            role = Role(**item)
            session.add(role)
            await session.flush()
        roles[role.role_type] = role

    await session.execute(
        text(
            "SELECT setval(pg_get_serial_sequence('roles', 'id_role'), "
            "COALESCE((SELECT MAX(id_role) FROM roles), 1))"
        )
    )
    await session.commit()
    return roles


async def seed_academic_catalog(
    session: AsyncSession,
) -> tuple[list[Faculty], list[Degree]]:
    """Siembra dos facultades y tres carreras de prueba en PostgreSQL."""
    fica = Faculty(
        faculty_name="Facultad de Ingeniería y Ciencias",
        faculty_alias="FICA",
    )
    fcam = Faculty(
        faculty_name="Facultad de Ciencias Agropecuarias y Medioambiente",
        faculty_alias="FCAM",
    )
    session.add_all([fica, fcam])
    await session.flush()

    deg_informatica = Degree(
        degree_name="Ingeniería Civil Informática",
        degree_id_faculty=fica.id_faculty,
    )
    deg_industrial = Degree(
        degree_name="Ingeniería Civil Industrial",
        degree_id_faculty=fica.id_faculty,
    )
    deg_agronomia = Degree(
        degree_name="Agronomía",
        degree_id_faculty=fcam.id_faculty,
    )
    session.add_all([deg_informatica, deg_industrial, deg_agronomia])
    await session.commit()
    return [fica, fcam], [deg_informatica, deg_industrial, deg_agronomia]


async def seed_coordinator(
    session: AsyncSession,
    firebase: FakeFirebaseRegistry,
    *,
    email: str = "coord.test@ufrontera.cl",
    name: str = "Ana",
    lastname: str = "Coordinadora",
    token: str = "coord-token",
) -> Coordinator:
    """Crea un coordinador persistido en BD y registra su token Firebase simulado."""
    roles = await seed_base_roles(session)
    user = User(
        user_name=name,
        user_lastname=lastname,
        user_email=email,
        user_id_role=roles["coordinador"].id_role,
    )
    session.add(user)
    await session.flush()

    coordinator = Coordinator(coordinator_id_user=user.id_user)
    session.add(coordinator)
    await session.commit()
    await session.refresh(coordinator)

    firebase.register(token=token, email=email, name=f"{name} {lastname}")
    return coordinator


async def seed_approved_student_staff(
    session: AsyncSession,
    firebase: FakeFirebaseRegistry,
    *,
    degree_id: int,
    email: str,
    rut: str,
    enrollment_number: str,
    token: str,
    name: str = "Estudiante",
    lastname: str = "Laborante",
    birth_date: date = date(2002, 5, 10),
    phone: str | None = "+56911112222",
    status: StaffStatus = StaffStatus.APPROVED,
) -> StudentStaff:
    """Crea un usuario y perfil de laborante persistido en BD y registra su token."""
    roles = await seed_base_roles(session)
    user = User(
        user_name=name,
        user_lastname=lastname,
        user_email=email,
        user_phone=phone,
        user_id_role=roles["laborante"].id_role,
    )
    session.add(user)
    await session.flush()

    staff = StudentStaff(
        staff_id_user=user.id_user,
        staff_rut=rut,
        staff_birth_date=birth_date,
        staff_enrollment_number=enrollment_number,
        staff_status=status,
        staff_id_degree=degree_id,
    )
    session.add(staff)
    await session.commit()
    await session.refresh(staff)

    firebase.register(token=token, email=email, name=f"{name} {lastname}")
    return staff
