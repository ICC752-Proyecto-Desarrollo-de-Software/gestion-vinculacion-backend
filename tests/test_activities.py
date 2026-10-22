"""Pruebas unitarias para el módulo de actividades (app/modules/activities).

Valida schemas Pydantic, lógica de negocio híbrida en ActivityService
y endpoints REST del router /api/activities.
"""

from datetime import UTC, datetime, timedelta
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
from app.modules.activities.schemas.activity_schema import (
    ActivityCreate,
    ActivityUpdate,
)
from app.modules.activities.services.activity_service import ActivityService
from app.shared.calendar.schemas.calendar_schema import CalendarEventResponse
from app.shared.calendar.services.calendar_service import get_calendar_service


@pytest.fixture

def mock_coordinator_user():
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-uid-123",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )


@pytest.fixture
def sample_activity_create_payload():
    """Genera datos de prueba válidos para crear una actividad."""
    now = datetime.now(UTC)
    return ActivityCreate(
        title="Taller Vocacional Liceo Pablo Neruda",
        description="Charla y talleres prácticos de ingeniería.",
        location="Temuco, Calle Balmaceda 123",
        start_datetime=now + timedelta(days=2),
        end_datetime=now + timedelta(days=2, hours=3),
        activity_type=ActivityType.VOCATIONAL_WORKSHOP,
        activity_payment=30000,
        attendees=["laborante@ufromail.cl"],
    )


def test_activity_schema_validation_success(sample_activity_create_payload):
    """Valida la creación correcta de esquemas Pydantic para actividades."""
    assert sample_activity_create_payload.title == "Taller Vocacional Liceo Pablo Neruda"
    assert sample_activity_create_payload.activity_type == ActivityType.VOCATIONAL_WORKSHOP
    assert sample_activity_create_payload.activity_payment == 30000
    assert sample_activity_create_payload.end_datetime > sample_activity_create_payload.start_datetime


def test_activity_schema_validation_invalid_dates():
    """Valida que falle si la fecha de término es anterior o igual a la de inicio."""
    now = datetime.now(UTC)
    with pytest.raises(ValueError, match="estrictamente posterior"):
        ActivityCreate(
            title="Actividad Inválida",
            start_datetime=now + timedelta(hours=2),
            end_datetime=now + timedelta(hours=1),
            activity_type=ActivityType.TALK,
        )


def test_activity_update_schema_validation():
    """Valida la actualización parcial de atributos de una actividad."""
    update = ActivityUpdate(
        title="Título Actualizado",
        activity_payment=45000,
        activity_status=ActivityStatus.FINISHED,
    )
    assert update.title == "Título Actualizado"
    assert update.activity_payment == 45000
    assert update.activity_status == ActivityStatus.FINISHED
    assert update.location is None


def test_activity_service_create_activity_success(
    mock_coordinator_user,
    sample_activity_create_payload,
):
    """Valida que create_activity registre primero en Calendar y luego persista en PostgreSQL."""
    import asyncio

    async def _run():
        mock_db = AsyncMock()
        mock_calendar_service = MagicMock()

        # Mock del evento creado en Calendar
        mock_calendar_service.create_event.return_value = CalendarEventResponse(
            id="cal-evt-999",
            summary=sample_activity_create_payload.title,
            description=sample_activity_create_payload.description,
            location=sample_activity_create_payload.location,
            start_time=sample_activity_create_payload.start_datetime,
            end_time=sample_activity_create_payload.end_datetime,
            attendees=["laborante@ufromail.cl"],
            html_link="https://calendar.google.com/test",
        )

        service = ActivityService(mock_db, mock_calendar_service)

        # Mock de resolución de coordinador y repositorio
        with (
            patch(
                "app.modules.activities.services.activity_service._resolve_coordinator_id",
                return_value=1,
            ),
            patch.object(
                service.repository,
                "create",
                side_effect=lambda act: act,
            ),
            patch.object(
                service.repository,
                "get_by_id",
                return_value=Activity(
                    id_activity="cal-evt-999",
                    activity_start_datetime=sample_activity_create_payload.start_datetime,
                    activity_end_datetime=sample_activity_create_payload.end_datetime,
                    activity_type=sample_activity_create_payload.activity_type,
                    activity_status=ActivityStatus.SCHEDULED,
                    activity_payment=30000,
                    activity_id_coordinator=1,
                ),
            ),
        ):
            response = await service.create_activity(
                sample_activity_create_payload,
                mock_coordinator_user,
            )

        assert response.id_activity == "cal-evt-999"
        assert response.title == sample_activity_create_payload.title
        assert response.activity_payment == 30000
        assert response.id_coordinator == 1
        mock_calendar_service.create_event.assert_called_once()

    asyncio.run(_run())



def test_activities_router_status():
    """Valida el endpoint de comprobación de operatividad /api/activities/status."""
    client = TestClient(app)
    response = client.get("/api/activities/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "activities" in data["message"]


def test_activities_router_get_by_id(mock_coordinator_user):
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
            activity_payment=20000,
            activity_id_coordinator=1,
        )

        client = TestClient(app)
        res = client.get("/api/activities/act-test-123")

    app.dependency_overrides.clear()

    assert res.status_code == 200
    body = res.json()
    assert body["id_activity"] == "act-test-123"
    assert body["title"] == "Feria Científica"
    assert body["activity_type"] == "feria"
    assert body["activity_payment"] == 20000
