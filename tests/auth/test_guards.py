"""Pruebas unitarias para los guards de autenticación y lógica de verificación de usuarios.

Valida la resolución de permisos en base de datos para coordinadores y laborantes,
el rechazo de roles no autorizados y el auto-registro condicional en verify_user.
"""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.models.coordinator_model import Coordinator
from app.auth.models.role_model import Role
from app.auth.models.user_model import User
from app.auth.schemas.auth_schema import FirebaseUserSchema, RoleEnum
from app.auth.services.user_service import verify_user
from app.core.config import settings


@pytest.fixture(autouse=True)
def mock_institutional_domains() -> Generator[None]:
    """Asegura que los dominios institucionales de settings sean consistentes durante los tests."""
    with (
        patch.object(settings, "COORDINATOR_VALID_EMAIL", "@ufrontera.cl"),
        patch.object(settings, "STUDENT_STAFF_VALID_EMAIL", "@ufromail.cl"),
    ):
        yield


@pytest.fixture
def coordinator_firebase_user() -> FirebaseUserSchema:
    """Genera usuario simulado de Firebase con rol coordinador."""
    return FirebaseUserSchema(
        uid="coord-uid",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )


@pytest.fixture
def student_firebase_user() -> FirebaseUserSchema:
    """Genera usuario simulado de Firebase con rol laborante."""
    return FirebaseUserSchema(
        uid="student-uid",
        email="estudiante@ufromail.cl",
        name="Estudiante Laborante",
    )


# --- Tests para coordinator_guard ---


@pytest.mark.anyio
async def test_coordinator_guard_user_not_in_db(
    coordinator_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que coordinator_guard rechace (403) si el usuario no existe en la BD."""
    mock_db = AsyncMock()

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=None,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await coordinator_guard(user=coordinator_firebase_user, db=mock_db)

        assert exc_info.value.status_code == 403
        assert "no se encuentra registrado" in exc_info.value.detail


@pytest.mark.anyio
async def test_coordinator_guard_user_is_not_coordinator(
    coordinator_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que coordinator_guard rechace (403) a un usuario registrado que no es coordinador."""
    mock_db = AsyncMock()
    fake_role = Role(id_role=2, role_type="laborante")
    fake_user = User(
        id_user=1,
        user_name="Juan",
        user_lastname="Pérez",
        user_email="coordinador@ufrontera.cl",
        user_id_role=2,
    )
    fake_user.role = fake_role
    fake_user.coordinator = None

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=fake_user,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await coordinator_guard(user=coordinator_firebase_user, db=mock_db)

        assert exc_info.value.status_code == 403
        assert "requiere rol de coordinador" in exc_info.value.detail


@pytest.mark.anyio
async def test_coordinator_guard_success_with_role(
    coordinator_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que coordinator_guard apruebe a un usuario con rol de coordinador en la BD."""
    mock_db = AsyncMock()
    fake_role = Role(id_role=1, role_type="coordinador")
    fake_user = User(
        id_user=2,
        user_name="Laura",
        user_lastname="Coordinadora",
        user_email="coordinador@ufrontera.cl",
        user_id_role=1,
    )
    fake_user.role = fake_role
    fake_user.coordinator = None

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=fake_user,
    ):
        result = await coordinator_guard(user=coordinator_firebase_user, db=mock_db)
        assert result.email == "coordinador@ufrontera.cl"


@pytest.mark.anyio
async def test_coordinator_guard_success_with_coordinator_model(
    coordinator_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que coordinator_guard apruebe a un usuario que posee extensión Coordinator."""
    mock_db = AsyncMock()
    fake_user = User(
        id_user=3,
        user_name="Pedro",
        user_lastname="Director",
        user_email="coordinador@ufrontera.cl",
        user_id_role=3,
    )
    fake_user.role = None
    fake_user.coordinator = Coordinator(id_coordinator=1, coordinator_id_user=3)

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=fake_user,
    ):
        result = await coordinator_guard(user=coordinator_firebase_user, db=mock_db)
        assert result.email == "coordinador@ufrontera.cl"


# --- Tests para student_staff_guard ---


@pytest.mark.anyio
async def test_student_staff_guard_user_not_in_db(
    student_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que student_staff_guard rechace (403) si el laborante no está registrado en la BD."""
    mock_db = AsyncMock()

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=None,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await student_staff_guard(user=student_firebase_user, db=mock_db)

        assert exc_info.value.status_code == 403
        assert "no se encuentra registrado" in exc_info.value.detail


@pytest.mark.anyio
async def test_student_staff_guard_user_is_not_student(
    student_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que student_staff_guard rechace (403) a un usuario que no tiene rol de laborante."""
    mock_db = AsyncMock()
    fake_role = Role(id_role=1, role_type="coordinador")
    fake_user = User(
        id_user=4,
        user_name="Carlos",
        user_lastname="Docente",
        user_email="estudiante@ufromail.cl",
        user_id_role=1,
    )
    fake_user.role = fake_role

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=fake_user,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await student_staff_guard(user=student_firebase_user, db=mock_db)

        assert exc_info.value.status_code == 403
        assert "requiere rol de laborante" in exc_info.value.detail


@pytest.mark.anyio
async def test_student_staff_guard_success(
    student_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que student_staff_guard apruebe a un usuario con rol de laborante en la BD."""
    mock_db = AsyncMock()
    fake_role = Role(id_role=2, role_type="laborante")
    fake_user = User(
        id_user=5,
        user_name="Ana",
        user_lastname="Laborante",
        user_email="estudiante@ufromail.cl",
        user_id_role=2,
    )
    fake_user.role = fake_role

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=fake_user,
    ):
        result = await student_staff_guard(user=student_firebase_user, db=mock_db)
        assert result.email == "estudiante@ufromail.cl"


# --- Tests para auto-registro en verify_user ---


@pytest.mark.anyio
async def test_verify_user_student_first_login_auto_registers(
    student_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que el primer login de un estudiante (@ufromail.cl) cree automáticamente el usuario en PostgreSQL."""
    mock_db = AsyncMock()
    fake_role = Role(id_role=2, role_type="laborante")
    new_created_user = User(
        id_user=10,
        user_name="Estudiante",
        user_lastname="Laborante",
        user_email="estudiante@ufromail.cl",
        user_id_role=2,
    )

    with (
        patch(
            "app.auth.repositories.auth_repository.get_user_by_email",
            new_callable=AsyncMock,
            return_value=None,
        ),
        patch(
            "app.auth.repositories.auth_repository.get_role_by_type",
            new_callable=AsyncMock,
            return_value=fake_role,
        ),
        patch(
            "app.auth.repositories.auth_repository.create_user",
            new_callable=AsyncMock,
            return_value=new_created_user,
        ) as mock_create_user,
    ):
        response = await verify_user(student_firebase_user, mock_db)

        assert response.email == "estudiante@ufromail.cl"
        assert response.role == RoleEnum.STUDENT_STAFF
        mock_create_user.assert_called_once()
        mock_db.commit.assert_called_once()


@pytest.mark.anyio
async def test_verify_user_student_subsequent_login_does_not_duplicate(
    student_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que en logins posteriores de un estudiante no se vuelva a llamar a create_user."""
    mock_db = AsyncMock()
    existing_user = User(
        id_user=10,
        user_name="Estudiante",
        user_lastname="Laborante",
        user_email="estudiante@ufromail.cl",
        user_id_role=2,
    )

    with (
        patch(
            "app.auth.repositories.auth_repository.get_user_by_email",
            new_callable=AsyncMock,
            return_value=existing_user,
        ),
        patch(
            "app.auth.repositories.auth_repository.create_user",
            new_callable=AsyncMock,
        ) as mock_create_user,
    ):
        response = await verify_user(student_firebase_user, mock_db)

        assert response.email == "estudiante@ufromail.cl"
        assert response.role == RoleEnum.STUDENT_STAFF
        mock_create_user.assert_not_called()


@pytest.mark.anyio
async def test_verify_user_coordinator_not_in_db_fails(
    coordinator_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que un coordinador que no está pre-registrado en la BD sea rechazado con 403."""
    mock_db = AsyncMock()

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=None,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await verify_user(coordinator_firebase_user, mock_db)

        assert exc_info.value.status_code == 403
        assert "no se encuentra registrado" in exc_info.value.detail
