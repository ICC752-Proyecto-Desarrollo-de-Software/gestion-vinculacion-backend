"""Pruebas de integración HTTP para los endpoints de asistencia de actividades.

Valida las operaciones GET y PATCH sobre `/api/activities/{activity_id}/attendance`
utilizando TestClient y mocks de dependencias de autenticación y base de datos.
"""

from collections.abc import Generator
from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import coordinator_guard
from app.auth.models.user_model import User
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)


@pytest.fixture
def coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-test-123",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )


@pytest.fixture
def mock_db() -> AsyncMock:
    """Genera mock de sesión asíncrona de base de datos."""
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    return session


@pytest.fixture
def client(
    coordinator_user: FirebaseUserSchema, mock_db: AsyncMock
) -> Generator[TestClient]:
    """Cliente de pruebas con inyección de guard de coordinador y sesión mock."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: mock_db
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


def create_sample_activity(
    activity_id: str = "act-test-100",
    status: ActivityStatus = ActivityStatus.SCHEDULED,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Activity:
    """Construye una instancia de prueba para Activity."""
    if start is None:
        start = datetime(2026, 11, 10, 10, 0, tzinfo=UTC)
    if end is None:
        end = datetime(2026, 11, 10, 13, 30, tzinfo=UTC)

    return Activity(
        id_activity=activity_id,
        activity_start_datetime=start,
        activity_end_datetime=end,
        activity_type=ActivityType.TALK,
        activity_status=status,
        activity_hourly_payment=30000,
        activity_id_coordinator=1,
    )


def create_sample_activity_staff(
    id_staff: int,
    id_activity: str = "act-test-100",
    attended: bool | None = None,
    name: str = "Laborante",
    lastname: str = "Prueba",
    email: str = "laborante@ufromail.cl",
    rut: str = "12345678-9",
) -> ActivityStaff:
    """Construye una instancia de prueba para ActivityStaff con relaciones asociadas."""
    user = User(
        id_user=id_staff,
        user_name=name,
        user_lastname=lastname,
        user_email=email,
        user_id_role=3,
    )
    student_staff = StudentStaff(
        id_staff=id_staff,
        staff_id_user=id_staff,
        staff_rut=rut,
        staff_birth_date=date(2001, 5, 20),
        staff_enrollment_number=f"2021{id_staff:04d}",
        staff_status=StaffStatus.APPROVED,
        staff_id_degree=1,
    )
    student_staff.user = user

    participation = ActivityStaff(
        id_activity_staff=id_staff,
        act_staff_id_activity=id_activity,
        act_staff_id_staff=id_staff,
        act_staff_attended=attended,
        act_staff_assigned_at=datetime(2026, 11, 1, 9, 0, tzinfo=UTC),
        act_staff_attendance_at=(
            datetime(2026, 11, 10, 13, 0, tzinfo=UTC) if attended is not None else None
        ),
    )
    participation.student_staff = student_staff
    return participation


def test_get_attendance_endpoint_success(client: TestClient) -> None:
    """GET exitoso con cómputo de horas trabajadas y métricas consolidadas."""
    activity = create_sample_activity(
        activity_id="act-test-100",
        start=datetime(2026, 11, 10, 10, 0, tzinfo=UTC),
        end=datetime(2026, 11, 10, 13, 30, tzinfo=UTC),  # 3.5 horas
    )
    staff_1 = create_sample_activity_staff(
        id_staff=1,
        attended=True,
        name="Martín",
        lastname="Reyes",
        email="m.reyes@ufromail.cl",
        rut="11111111-1",
    )
    staff_2 = create_sample_activity_staff(
        id_staff=2,
        attended=False,
        name="Carla",
        lastname="Vera",
        email="c.vera@ufromail.cl",
        rut="22222222-2",
    )
    staff_3 = create_sample_activity_staff(
        id_staff=3,
        attended=None,
        name="Esteban",
        lastname="Díaz",
        email="e.diaz@ufromail.cl",
        rut="33333333-3",
    )

    with (
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
            new_callable=AsyncMock,
        ) as mock_get_act,
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_staff_list",
            new_callable=AsyncMock,
        ) as mock_get_staff,
    ):
        mock_get_act.return_value = activity
        mock_get_staff.return_value = [staff_1, staff_2, staff_3]

        response = client.get("/api/activities/act-test-100/attendance")

    assert response.status_code == 200
    data = response.json()

    assert data["id_activity"] == "act-test-100"
    assert data["activity_duration_hours"] == 3.5
    assert data["total_assigned"] == 3
    assert data["total_attended"] == 1

    staff_list = data["staff"]
    assert len(staff_list) == 3

    # Laborante 1 asistió: horas trabajadas = duración (3.5)
    assert staff_list[0]["id_staff"] == 1
    assert staff_list[0]["attended"] is True
    assert staff_list[0]["hours_worked"] == 3.5
    assert staff_list[0]["staff_name"] == "Martín Reyes"
    assert staff_list[0]["staff_rut"] == "11111111-1"

    # Laborante 2 no asistió: horas trabajadas = 0.0
    assert staff_list[1]["id_staff"] == 2
    assert staff_list[1]["attended"] is False
    assert staff_list[1]["hours_worked"] == 0.0

    # Laborante 3 pendiente: horas trabajadas = 0.0
    assert staff_list[2]["id_staff"] == 3
    assert staff_list[2]["attended"] is None
    assert staff_list[2]["hours_worked"] == 0.0


def test_patch_attendance_endpoint_success(
    client: TestClient, mock_db: AsyncMock
) -> None:
    """PATCH exitoso por lote con actualización atómica y múltiples estados (True, False, None)."""
    activity = create_sample_activity(
        activity_id="act-test-100",
        start=datetime(2026, 11, 10, 10, 0, tzinfo=UTC),
        end=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),  # 2.0 horas
    )
    staff_1 = create_sample_activity_staff(id_staff=1, attended=None)
    staff_2 = create_sample_activity_staff(id_staff=2, attended=None)
    staff_3 = create_sample_activity_staff(id_staff=3, attended=True)

    with (
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
            new_callable=AsyncMock,
        ) as mock_get_act,
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_staff_list",
            new_callable=AsyncMock,
        ) as mock_get_staff,
    ):
        mock_get_act.return_value = activity
        mock_get_staff.return_value = [staff_1, staff_2, staff_3]

        payload = {
            "items": [
                {"id_staff": 1, "attended": True},
                {"id_staff": 2, "attended": False},
                {"id_staff": 3, "attended": None},
            ]
        }
        response = client.patch(
            "/api/activities/act-test-100/attendance",
            json=payload,
        )

    assert response.status_code == 200
    data = response.json()

    assert data["updated_count"] == 3
    assert mock_db.commit.called

    items = data["items"]
    assert len(items) == 3

    # Staff 1: True -> 2.0 horas trabajadas, attendance_at registrado
    assert items[0]["id_staff"] == 1
    assert items[0]["attended"] is True
    assert items[0]["hours_worked"] == 2.0
    assert items[0]["attendance_at"] is not None

    # Staff 2: False -> 0.0 horas trabajadas, attendance_at registrado
    assert items[1]["id_staff"] == 2
    assert items[1]["attended"] is False
    assert items[1]["hours_worked"] == 0.0
    assert items[1]["attendance_at"] is not None

    # Staff 3: None -> 0.0 horas trabajadas, attendance_at reiniciado a None
    assert items[2]["id_staff"] == 3
    assert items[2]["attended"] is None
    assert items[2]["hours_worked"] == 0.0
    assert items[2]["attendance_at"] is None


def test_attendance_activity_not_found(client: TestClient) -> None:
    """Validación 404 si la actividad no existe tanto en GET como en PATCH."""
    with patch(
        "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
        new_callable=AsyncMock,
    ) as mock_get_act:
        mock_get_act.return_value = None

        # GET inexistente
        get_response = client.get("/api/activities/act-inexistente/attendance")
        assert get_response.status_code == 404
        assert "no encontrada" in get_response.json()["detail"].lower()

        # PATCH inexistente
        patch_response = client.patch(
            "/api/activities/act-inexistente/attendance",
            json={"items": [{"id_staff": 1, "attended": True}]},
        )
        assert patch_response.status_code == 404
        assert "no encontrada" in patch_response.json()["detail"].lower()


def test_patch_attendance_cancelled_activity(client: TestClient) -> None:
    """Validación 400 si la actividad se encuentra en estado CANCELLED."""
    cancelled_activity = create_sample_activity(
        activity_id="act-cancelled-99",
        status=ActivityStatus.CANCELLED,
    )

    with patch(
        "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
        new_callable=AsyncMock,
    ) as mock_get_act:
        mock_get_act.return_value = cancelled_activity

        response = client.patch(
            "/api/activities/act-cancelled-99/attendance",
            json={"items": [{"id_staff": 1, "attended": True}]},
        )

    assert response.status_code == 400
    assert "cancelada" in response.json()["detail"].lower()


def test_patch_attendance_unassigned_staff(
    client: TestClient, mock_db: AsyncMock
) -> None:
    """Validación 400 si se intenta registrar un laborante no asignado formalmente."""
    activity = create_sample_activity(activity_id="act-test-100")
    assigned_staff = create_sample_activity_staff(id_staff=10)

    with (
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
            new_callable=AsyncMock,
        ) as mock_get_act,
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_staff_list",
            new_callable=AsyncMock,
        ) as mock_get_staff,
    ):
        mock_get_act.return_value = activity
        mock_get_staff.return_value = [assigned_staff]

        # El laborante con id_staff=999 no está en la lista de asignados (solo está el 10)
        response = client.patch(
            "/api/activities/act-test-100/attendance",
            json={"items": [{"id_staff": 999, "attended": True}]},
        )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "999" in detail
    assert "no está asignado" in detail

    # Garantizar que no se llamó a commit
    assert not mock_db.commit.called
