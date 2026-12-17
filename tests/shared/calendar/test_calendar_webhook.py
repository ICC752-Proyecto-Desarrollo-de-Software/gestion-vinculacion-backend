"""Pruebas unitarias para el webhook de notificaciones push de Google Calendar.

Valida la autenticación del canal por token, la respuesta ante pings de sincronización de Google
y la reconciliación de eventos en CalendarSyncService.
"""

from collections.abc import Generator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.repositories.activity_repository import ActivityRepository
from app.modules.activities.services.activity_sync_service import (
    reconcile_event_by_id,
    reconcile_single_event,
)
from app.shared.calendar.schemas.calendar_schema import CalendarEventResponse
from app.shared.calendar.services.calendar_service import (
    CalendarEventNotFoundError,
    CalendarService,
)
from app.shared.calendar.services.calendar_sync_service import CalendarSyncService
from app.shared.time_utils import ensure_santiago


@pytest.fixture
def client() -> Generator[TestClient]:
    """Genera un cliente HTTP de pruebas y limpia dependencias al finalizar."""
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_calendar_webhook_invalid_token(client: TestClient) -> None:
    """Valida que peticiones con token de verificación incorrecto sean rechazadas con 401."""
    from pydantic import SecretStr

    headers = {
        "X-Goog-Channel-ID": "channel-123",
        "X-Goog-Channel-Token": "token-falso-invalido",
        "X-Goog-Resource-State": "exists",
    }
    with patch.object(
        settings, "GOOGLE_CALENDAR_WEBHOOK_SECRET", SecretStr("secreto-valido")
    ):
        response = client.post("/api/calendar/notifications", headers=headers)
    assert response.status_code == 401
    assert "Token de verificación" in response.json()["detail"]


def test_calendar_webhook_sync_handshake(client: TestClient) -> None:
    """Valida que el handshake inicial de Google ('sync') responda 200 OK inmediatamente."""
    from pydantic import SecretStr

    headers = {
        "X-Goog-Channel-ID": "channel-123",
        "X-Goog-Channel-Token": "secreto-valido",
        "X-Goog-Resource-State": "sync",
    }
    with patch.object(
        settings, "GOOGLE_CALENDAR_WEBHOOK_SECRET", SecretStr("secreto-valido")
    ):
        response = client.post("/api/calendar/notifications", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_calendar_webhook_exists_enqueues_background(client: TestClient) -> None:
    """Valida que una notificación de cambio ('exists') encole la sincronización y responda 200."""
    from pydantic import SecretStr

    headers = {
        "X-Goog-Channel-ID": "channel-123",
        "X-Goog-Channel-Token": "secreto-valido",
        "X-Goog-Resource-State": "exists",
    }
    with (
        patch.object(
            settings, "GOOGLE_CALENDAR_WEBHOOK_SECRET", SecretStr("secreto-valido")
        ),
        patch(
            "app.shared.calendar.routers.calendar_router._run_background_sync",
            new_callable=AsyncMock,
        ),
    ):
        response = client.post("/api/calendar/notifications", headers=headers)

    assert response.status_code == 200
    assert response.json()["status"] == "queued"


@pytest.mark.anyio
async def test_reconcile_cancelled_event() -> None:
    """Valida que un evento cancelado en Google Calendar pase a 'cancelada' en PostgreSQL."""
    mock_db = AsyncMock()
    repo = ActivityRepository(mock_db)

    raw_event = {
        "id": "cal-evt-to-cancel",
        "status": "cancelled",
    }

    existing_activity = Activity(
        id_activity="cal-evt-to-cancel",
        activity_start_datetime=datetime(2026, 10, 20, 10, 0, tzinfo=UTC),
        activity_end_datetime=datetime(2026, 10, 20, 12, 0, tzinfo=UTC),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.SCHEDULED,
        activity_id_coordinator=1,
    )

    with (
        patch.object(repo, "get_by_id", return_value=existing_activity),
        patch.object(
            repo, "update_status", new_callable=AsyncMock
        ) as mock_update_status,
    ):
        await reconcile_single_event(mock_db, repo, raw_event)
        mock_update_status.assert_called_once_with(
            existing_activity, ActivityStatus.CANCELLED
        )


@pytest.mark.anyio
async def test_reconcile_new_external_event() -> None:
    """Valida que un evento nuevo creado en Google Calendar se registre en PostgreSQL."""
    mock_db = AsyncMock()
    repo = ActivityRepository(mock_db)

    raw_event = {
        "id": "new-external-evt",
        "summary": "Taller creado en Google Calendar Web",
        "status": "confirmed",
        "start": {"dateTime": "2026-11-15T14:00:00Z"},
        "end": {"dateTime": "2026-11-15T16:00:00Z"},
        "creator": {"email": "coordinador@ufrontera.cl"},
    }

    with (
        patch.object(repo, "get_by_id", return_value=None),
        patch(
            "app.modules.activities.services.activity_sync_service.resolve_coordinator_by_email",
            return_value=1,
        ),
        patch.object(repo, "create", new_callable=AsyncMock) as mock_create,
    ):
        await reconcile_single_event(mock_db, repo, raw_event)
        mock_create.assert_called_once()
        created_obj = mock_create.call_args[0][0]
        assert created_obj.id_activity == "new-external-evt"
        assert created_obj.activity_type == ActivityType.OTHER
        assert created_obj.activity_status == ActivityStatus.SCHEDULED
        assert created_obj.activity_id_coordinator == 1


@pytest.mark.anyio
async def test_reconcile_event_404_healthy_service_cancels_activity() -> None:
    """Valida que ante error 404 con servicio saludable, la actividad pase a ActivityStatus.CANCELLED."""
    mock_db = AsyncMock()
    mock_calendar_service = MagicMock(spec=CalendarService)
    mock_calendar_service.get_event.side_effect = CalendarEventNotFoundError(
        "Evento cal-404-evt no encontrado en Google Calendar."
    )

    existing_activity = Activity(
        id_activity="cal-404-evt",
        activity_start_datetime=datetime(2026, 10, 20, 10, 0, tzinfo=UTC),
        activity_end_datetime=datetime(2026, 10, 20, 12, 0, tzinfo=UTC),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.SCHEDULED,
        activity_id_coordinator=1,
    )

    sync_service = CalendarSyncService(mock_db, mock_calendar_service)

    with (
        patch.object(
            sync_service.activity_repo, "get_by_id", return_value=existing_activity
        ),
        patch.object(
            sync_service.activity_repo, "update_status", new_callable=AsyncMock
        ) as mock_update_status,
    ):
        await reconcile_event_by_id(
            mock_db,
            sync_service.activity_repo,
            mock_calendar_service,
            "cal-404-evt",
        )
        mock_update_status.assert_called_once_with(
            existing_activity, ActivityStatus.CANCELLED
        )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "error_instance",
    [
        ConnectionError("Fallo de resolución DNS con googleapis.com"),
        TimeoutError("Tiempo de espera agotado al conectar"),
        RuntimeError("Error de red o conexión al comunicarse con Google Calendar"),
        RuntimeError("502 Server Error: Bad Gateway"),
        RuntimeError("503 Service Unavailable"),
    ],
)
async def test_reconcile_event_network_or_502_503_does_not_mutate_activity(
    error_instance: Exception,
) -> None:
    """Valida que ante error de red o 502/503, no se muta el estado de la actividad en base de datos."""
    mock_db = AsyncMock()
    mock_calendar_service = MagicMock(spec=CalendarService)
    mock_calendar_service.get_event.side_effect = error_instance

    existing_activity = Activity(
        id_activity="cal-transient-err",
        activity_start_datetime=datetime(2026, 10, 20, 10, 0, tzinfo=UTC),
        activity_end_datetime=datetime(2026, 10, 20, 12, 0, tzinfo=UTC),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.SCHEDULED,
        activity_id_coordinator=1,
    )

    sync_service = CalendarSyncService(mock_db, mock_calendar_service)

    with (
        patch.object(
            sync_service.activity_repo, "get_by_id", return_value=existing_activity
        ),
        patch.object(
            sync_service.activity_repo, "update_status", new_callable=AsyncMock
        ) as mock_update_status,
        patch.object(
            sync_service.activity_repo, "update", new_callable=AsyncMock
        ) as mock_update,
    ):
        with pytest.raises((ConnectionError, TimeoutError, OSError, RuntimeError)):
            await sync_service.reconcile_event_by_id("cal-transient-err")

        mock_update_status.assert_not_called()
        mock_update.assert_not_called()
        assert existing_activity.activity_status == ActivityStatus.SCHEDULED


@pytest.mark.anyio
async def test_process_notification_invokes_list_events_incremental_with_show_deleted() -> (
    None
):
    """Valida que process_notification invoque list_events_incremental con show_deleted=True."""
    mock_db = AsyncMock()
    mock_calendar_service = MagicMock(spec=CalendarService)

    cancelled_event = {
        "id": "evt-cancelled-from-google",
        "status": "cancelled",
    }
    mock_calendar_service.list_events_incremental.return_value = (
        [cancelled_event],
        "new-sync-token-999",
    )

    existing_activity = Activity(
        id_activity="evt-cancelled-from-google",
        activity_start_datetime=datetime(2026, 10, 20, 10, 0, tzinfo=UTC),
        activity_end_datetime=datetime(2026, 10, 20, 12, 0, tzinfo=UTC),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.SCHEDULED,
        activity_id_coordinator=1,
    )

    sync_service = CalendarSyncService(mock_db, mock_calendar_service)

    with (
        patch.object(
            sync_service.activity_repo, "get_by_id", return_value=existing_activity
        ),
        patch.object(
            sync_service.activity_repo, "update_status", new_callable=AsyncMock
        ) as mock_update_status,
    ):
        next_token = await sync_service.process_notification(sync_token="old-token")

    assert next_token == "new-sync-token-999"
    mock_calendar_service.list_events_incremental.assert_called_once_with(
        sync_token="old-token",
        show_deleted=True,
    )
    mock_update_status.assert_called_once_with(
        existing_activity, ActivityStatus.CANCELLED
    )


@pytest.mark.anyio
async def test_reconcile_event_by_id_success_path_preserves_and_updates_exact_dates() -> (
    None
):
    """Valida que un evento confirmado retornado por get_event actualice las fechas reales y no con datetime.now."""
    mock_db = AsyncMock()
    mock_calendar_service = MagicMock(spec=CalendarService)

    event_start = datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    event_end = datetime(2026, 12, 15, 16, 0, tzinfo=UTC)

    mock_calendar_service.get_event.return_value = CalendarEventResponse(
        id="cal-success-evt",
        summary="Feria Científica Confirmada",
        start_time=event_start,
        end_time=event_end,
        attendees=[],
        status="confirmed",
    )

    old_start = datetime(2026, 10, 20, 10, 0, tzinfo=UTC)
    old_end = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
    existing_activity = Activity(
        id_activity="cal-success-evt",
        activity_start_datetime=old_start,
        activity_end_datetime=old_end,
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.SCHEDULED,
        activity_id_coordinator=1,
    )

    sync_service = CalendarSyncService(mock_db, mock_calendar_service)

    with (
        patch.object(
            sync_service.activity_repo, "get_by_id", return_value=existing_activity
        ),
        patch.object(
            sync_service.activity_repo, "update", new_callable=AsyncMock
        ) as mock_update,
    ):
        await sync_service.reconcile_event_by_id("cal-success-evt")

        mock_update.assert_called_once_with(existing_activity)
        assert existing_activity.activity_start_datetime == ensure_santiago(event_start)
        assert existing_activity.activity_end_datetime == ensure_santiago(event_end)
