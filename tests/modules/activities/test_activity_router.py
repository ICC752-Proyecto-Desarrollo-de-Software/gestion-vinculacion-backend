"""Pruebas de integración HTTP para los endpoints del router de actividades.

Valida las operaciones de verificación de estado y obtención unificada de actividad
por identificador sobre `/api/activities` con TestClient y dependencias simuladas.
"""

from collections.abc import Generator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import auth_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.shared.calendar.schemas.calendar_schema import CalendarEventResponse
from app.shared.calendar.services.calendar_service import get_calendar_service


@pytest.fixture
def mock_coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-uid-123",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )


@pytest.fixture
def client() -> Generator[TestClient]:
    """Cliente de pruebas con limpieza de dependencias sobrescritas."""
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


def test_activities_router_status(client: TestClient) -> None:
    """Valida el endpoint de comprobación de operatividad /api/activities/status."""
    response = client.get("/api/activities/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "activities" in data["message"]


def test_activities_router_get_by_id(
    client: TestClient,
    mock_coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /api/activities/{id} retorne el DTO unificado."""
    app.dependency_overrides[auth_guard] = lambda: mock_coordinator_user

    mock_db = AsyncMock()
    app.dependency_overrides[get_db] = lambda: mock_db

    mock_cal = MagicMock()
    mock_cal.get_event.return_value = CalendarEventResponse(
        id="act-test-123",
        summary="Feria Científica",
        description="Feria anual escolar",
        location="Gimnasio Olímpico",
        start_time=datetime(2026, 11, 10, 9, 0, tzinfo=UTC),
        end_time=datetime(2026, 11, 10, 14, 0, tzinfo=UTC),
        attendees=[],
    )
    app.dependency_overrides[get_calendar_service] = lambda: mock_cal

    with patch(
        "app.modules.activities.repositories.activity_repository.ActivityRepository.get_by_id",
        new_callable=AsyncMock,
    ) as mock_get:
        mock_get.return_value = Activity(
            id_activity="act-test-123",
            activity_start_datetime=datetime(2026, 11, 10, 9, 0, tzinfo=UTC),
            activity_end_datetime=datetime(2026, 11, 10, 14, 0, tzinfo=UTC),
            activity_type=ActivityType.FAIR,
            activity_status=ActivityStatus.SCHEDULED,
            activity_hourly_payment=20000,
            activity_id_coordinator=1,
        )

        res = client.get("/api/activities/act-test-123")

    assert res.status_code == 200
    body = res.json()
    assert body["id_activity"] == "act-test-123"
    assert body["title"] == "Feria Científica"
    assert body["activity_type"] == "feria"
    assert body["activity_hourly_payment"] == 20000


def test_activities_router_direct_service_override(
    client: TestClient,
    mock_coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /api/activities/{id} respete la inyección directa de get_activity_service."""
    from app.modules.activities.dependencies import get_activity_service
    from app.modules.activities.schemas.activity_schema import ActivityResponse

    app.dependency_overrides[auth_guard] = lambda: mock_coordinator_user

    mock_service = AsyncMock()
    mock_service.get_activity.return_value = ActivityResponse(
        id_activity="act-injected-999",
        title="Charla Inyectada",
        description="Descripción inyectada",
        location="Auditorio",
        start_datetime=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
        end_datetime=datetime(2026, 11, 20, 12, 0, tzinfo=UTC),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.SCHEDULED,
        activity_hourly_payment=15000,
        id_coordinator=1,
    )
    app.dependency_overrides[get_activity_service] = lambda: mock_service

    res = client.get("/api/activities/act-injected-999")
    assert res.status_code == 200
    body = res.json()
    assert body["id_activity"] == "act-injected-999"
    assert body["title"] == "Charla Inyectada"
    mock_service.get_activity.assert_awaited_once_with("act-injected-999")


def test_activities_router_direct_attendance_service_override(
    client: TestClient,
    mock_coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /api/activities/{id}/attendance respete la inyección directa de get_attendance_service."""
    from app.auth.guards.auth_guard import coordinator_guard
    from app.modules.activities.dependencies import get_attendance_service
    from app.modules.activities.schemas.attendance_schema import (
        ActivityAttendanceListResponse,
    )

    app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator_user

    mock_attendance = AsyncMock()
    mock_attendance.get_attendance.return_value = ActivityAttendanceListResponse(
        id_activity="act-attend-100",
        total_assigned=0,
        total_attended=0,
        activity_duration_hours=2.0,
        items=[],
    )
    app.dependency_overrides[get_attendance_service] = lambda: mock_attendance

    res = client.get("/api/activities/act-attend-100/attendance")
    assert res.status_code == 200
    body = res.json()
    assert body["id_activity"] == "act-attend-100"
    assert body["items"] == []
    mock_attendance.get_attendance.assert_awaited_once_with("act-attend-100")
