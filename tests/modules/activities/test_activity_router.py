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
