"""Pruebas unitarias para la lógica de negocio en ActivityService.

Valida la orquestación híbrida de creación de actividades registrando primero en
Google Calendar y luego persistiendo la actividad en la base de datos PostgreSQL.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.schemas.activity_schema import ActivityCreate
from app.modules.activities.services.activity_service import ActivityService
from app.shared.calendar.schemas.calendar_schema import CalendarEventResponse


@pytest.fixture
def mock_coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-uid-123",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )


@pytest.fixture
def sample_activity_create_payload() -> ActivityCreate:
    """Genera datos de prueba válidos para crear una actividad."""
    now = datetime.now(UTC)
    return ActivityCreate(
        title="Taller Vocacional Liceo Pablo Neruda",
        description="Charla y talleres prácticos de ingeniería.",
        location="Temuco, Calle Balmaceda 123",
        start_datetime=now + timedelta(days=2),
        end_datetime=now + timedelta(days=2, hours=3),
        activity_type=ActivityType.VOCATIONAL_WORKSHOP,
        activity_hourly_payment=30000,
        attendees=["laborante@ufromail.cl"],
    )


@pytest.mark.anyio
async def test_activity_service_create_activity_success(
    mock_coordinator_user: FirebaseUserSchema,
    sample_activity_create_payload: ActivityCreate,
) -> None:
    """Valida que create_activity registre primero en Calendar y luego persista en PostgreSQL."""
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
                activity_hourly_payment=30000,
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
    assert response.activity_hourly_payment == 30000
    assert response.id_coordinator == 1
    mock_calendar_service.create_event.assert_called_once()
