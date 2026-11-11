"""Pruebas HTTP del router de disponibilidad horaria."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    AvailabilityCheckRequest,
    AvailabilityCheckResponse,
    ClassBlockCreate,
    StaffAvailabilityResult,
)
from app.shared.time_utils import SANTIAGO_TZ

SCHEDULE_SERVICE = "app.modules.student_staff.routers.schedule_router.ScheduleService"


@pytest.fixture
def student_user() -> FirebaseUserSchema:
    """Usuario simulado con rol de laborante."""
    return FirebaseUserSchema(
        uid="student-uid",
        email="laborante@ufromail.cl",
        name="Estudiante Laborante",
    )


@pytest.fixture
def coordinator_user() -> FirebaseUserSchema:
    """Usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-uid",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )


@pytest.fixture
def mock_db() -> AsyncMock:
    """Sesión asíncrona simulada."""
    return AsyncMock()


@pytest.fixture
def client():
    """Cliente de pruebas con limpieza de overrides al finalizar."""
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


def _schedule_response() -> AcademicScheduleResponse:
    """DTO válido de horario para respuestas simuladas."""
    return AcademicScheduleResponse(
        id_schedule=7,
        schedule_id_staff=1,
        schedule_semester=2,
        schedule_year=2026,
        schedule_uploaded_at=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
        schedule_comments=None,
        class_blocks=[],
    )


def _check_response() -> AvailabilityCheckResponse:
    """DTO válido de verificación masiva para respuestas simuladas."""
    return AvailabilityCheckResponse(
        start_datetime=datetime(2026, 11, 10, 10, 0, tzinfo=SANTIAGO_TZ),
        end_datetime=datetime(2026, 11, 10, 12, 0, tzinfo=SANTIAGO_TZ),
        year=2026,
        semester=2,
        results=[
            StaffAvailabilityResult(
                id_staff=1,
                staff_name="Ana López",
                staff_email="ana@ufromail.cl",
                has_schedule=True,
                is_busy=True,
            )
        ],
        missing_staff_ids=[],
    )


def _override(guard, user, db: AsyncMock) -> None:
    """Reemplaza el guard indicado y la sesión de base de datos."""
    app.dependency_overrides[guard] = lambda: user
    app.dependency_overrides[get_db] = lambda: db


def test_availability_routes_are_registered() -> None:
    """Las rutas del router de disponibilidad están montadas bajo /api."""
    paths = set(app.openapi()["paths"])

    assert "/api/student-staff/availability" in paths
    assert "/api/student-staff/availability/upload" in paths
    assert "/api/student-staff/availability/comment" in paths
    assert "/api/student-staff/availability/check" in paths
    assert "/api/student-staff/availability/staff/{staff_id}" in paths


def test_get_my_availability_success(
    client: TestClient, student_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """GET /availability delega en el servicio con año y semestre."""
    _override(student_staff_guard, student_user, mock_db)

    with patch(SCHEDULE_SERVICE) as MockService:
        MockService.return_value.get_my_schedule = AsyncMock(
            return_value=_schedule_response()
        )
        response = client.get("/api/student-staff/availability?year=2026&semester=2")

    assert response.status_code == 200
    assert response.json()["id_schedule"] == 7
    MockService.return_value.get_my_schedule.assert_awaited_once_with(
        student_user, 2026, 2
    )


@pytest.mark.parametrize(
    "query",
    [
        "year=1999&semester=2",
        "year=2101&semester=2",
        "year=2026&semester=0",
        "year=2026&semester=3",
        "semester=2",
        "year=2026",
    ],
)
def test_get_my_availability_rejects_invalid_query(
    client: TestClient,
    student_user: FirebaseUserSchema,
    mock_db: AsyncMock,
    query: str,
) -> None:
    """Año o semestre fuera de rango generan 422."""
    _override(student_staff_guard, student_user, mock_db)

    response = client.get(f"/api/student-staff/availability?{query}")

    assert response.status_code == 422


def test_get_my_availability_requires_auth(client: TestClient) -> None:
    """Sin token se rechaza la consulta."""
    response = client.get("/api/student-staff/availability?year=2026&semester=2")

    assert response.status_code in (401, 403)


def test_upload_availability_success(
    client: TestClient, student_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """POST /availability/upload delega con archivo, periodo y comentario."""
    _override(student_staff_guard, student_user, mock_db)

    with patch(SCHEDULE_SERVICE) as MockService:
        MockService.return_value.upload_schedule_excel = AsyncMock(
            return_value=_schedule_response()
        )
        response = client.post(
            "/api/student-staff/availability/upload",
            data={"year": "2026", "semester": "2", "comments": "nota"},
            files={
                "file": (
                    "horario.xlsx",
                    b"contenido",
                    (
                        "application/vnd.openxmlformats-officedocument"
                        ".spreadsheetml.sheet"
                    ),
                )
            },
        )

    assert response.status_code == 201
    args = MockService.return_value.upload_schedule_excel.await_args.args
    assert args[0] == student_user
    assert args[2:] == (2026, 2, "nota")


def test_upload_availability_rejects_invalid_year(
    client: TestClient, student_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """El año enviado por formulario también se valida."""
    _override(student_staff_guard, student_user, mock_db)

    response = client.post(
        "/api/student-staff/availability/upload",
        data={"year": "1999", "semester": "2"},
        files={"file": ("horario.xlsx", b"contenido", "application/xml")},
    )

    assert response.status_code == 422


def test_update_availability_success(
    client: TestClient, student_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """PUT /availability reemplaza los bloques del periodo."""
    _override(student_staff_guard, student_user, mock_db)
    payload = {
        "schedule_comments": "nota",
        "blocks": [
            {
                "block_subject_name": "Cálculo I",
                "block_subject_code": "MAT101",
                "block_weekday": 1,
                "block_start_time": "08:00:00",
                "block_end_time": "09:30:00",
            }
        ],
    }

    with patch(SCHEDULE_SERVICE) as MockService:
        MockService.return_value.update_my_schedule = AsyncMock(
            return_value=_schedule_response()
        )
        response = client.put(
            "/api/student-staff/availability?year=2026&semester=2",
            json=payload,
        )

    assert response.status_code == 200
    args = MockService.return_value.update_my_schedule.await_args.args
    assert args[:3] == (student_user, 2026, 2)
    assert isinstance(args[3][0], ClassBlockCreate)
    assert args[4] == "nota"


def test_update_availability_rejects_invalid_block(
    client: TestClient, student_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """Un bloque con término anterior al inicio genera 422."""
    _override(student_staff_guard, student_user, mock_db)
    payload = {
        "blocks": [
            {
                "block_subject_name": "Cálculo I",
                "block_subject_code": "MAT101",
                "block_weekday": 1,
                "block_start_time": "10:00:00",
                "block_end_time": "09:00:00",
            }
        ]
    }

    response = client.put(
        "/api/student-staff/availability?year=2026&semester=2",
        json=payload,
    )

    assert response.status_code == 422


def test_update_comment_success(
    client: TestClient, student_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """PATCH /availability/comment actualiza solo el comentario."""
    _override(student_staff_guard, student_user, mock_db)

    with patch(SCHEDULE_SERVICE) as MockService:
        MockService.return_value.update_schedule_comments_only = AsyncMock(
            return_value=_schedule_response()
        )
        response = client.patch(
            "/api/student-staff/availability/comment?year=2026&semester=2",
            json={"schedule_comments": "nueva nota"},
        )

    assert response.status_code == 200
    args = MockService.return_value.update_schedule_comments_only.await_args.args
    assert args == (student_user, 2026, 2, "nueva nota")


def test_delete_comment_success(
    client: TestClient, student_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """DELETE /availability/comment limpia el comentario."""
    _override(student_staff_guard, student_user, mock_db)

    with patch(SCHEDULE_SERVICE) as MockService:
        MockService.return_value.delete_schedule_comments = AsyncMock(
            return_value=_schedule_response()
        )
        response = client.delete(
            "/api/student-staff/availability/comment?year=2026&semester=2"
        )

    assert response.status_code == 200
    MockService.return_value.delete_schedule_comments.assert_awaited_once_with(
        student_user, 2026, 2
    )


def test_get_staff_availability_success(
    client: TestClient, coordinator_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """GET /availability/staff/{id} consulta el horario de un laborante."""
    _override(coordinator_guard, coordinator_user, mock_db)

    with patch(SCHEDULE_SERVICE) as MockService:
        MockService.return_value.get_schedule_by_staff_id = AsyncMock(
            return_value=_schedule_response()
        )
        response = client.get(
            "/api/student-staff/availability/staff/5?year=2026&semester=2"
        )

    assert response.status_code == 200
    MockService.return_value.get_schedule_by_staff_id.assert_awaited_once_with(
        5, 2026, 2
    )


def test_check_availability_success(
    client: TestClient, coordinator_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """POST /availability/check delega la verificación masiva."""
    _override(coordinator_guard, coordinator_user, mock_db)
    payload = {
        "start_datetime": "2026-11-10T10:00:00",
        "end_datetime": "2026-11-10T12:00:00",
        "staff_ids": [1],
    }

    with patch(SCHEDULE_SERVICE) as MockService:
        MockService.return_value.check_batch_availability = AsyncMock(
            return_value=_check_response()
        )
        response = client.post(
            "/api/student-staff/availability/check",
            json=payload,
        )

    assert response.status_code == 200
    assert response.json()["year"] == 2026
    args = MockService.return_value.check_batch_availability.await_args.args
    assert isinstance(args[0], AvailabilityCheckRequest)
    assert args[0].staff_ids == [1]


def test_check_availability_rejects_invalid_range(
    client: TestClient, coordinator_user: FirebaseUserSchema, mock_db: AsyncMock
) -> None:
    """Un rango invertido genera 422 antes de llamar al servicio."""
    _override(coordinator_guard, coordinator_user, mock_db)
    payload = {
        "start_datetime": "2026-11-10T12:00:00",
        "end_datetime": "2026-11-10T10:00:00",
    }

    response = client.post(
        "/api/student-staff/availability/check",
        json=payload,
    )

    assert response.status_code == 422


def test_check_availability_requires_auth(client: TestClient) -> None:
    """Sin token se rechaza la verificación masiva."""
    response = client.post(
        "/api/student-staff/availability/check",
        json={
            "start_datetime": "2026-11-10T10:00:00",
            "end_datetime": "2026-11-10T12:00:00",
        },
    )

    assert response.status_code in (401, 403)
