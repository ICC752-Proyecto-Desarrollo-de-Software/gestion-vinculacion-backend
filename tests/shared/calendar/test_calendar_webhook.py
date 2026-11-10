"""Pruebas unitarias para el webhook de notificaciones push de Google Calendar.

Valida la autenticación del canal por token, la respuesta ante pings de sincronización de Google
y la reconciliación de eventos en CalendarSyncService.
"""

from collections.abc import Generator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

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
from app.shared.calendar.services.calendar_sync_service import reconcile_single_event


@pytest.fixture
def client() -> Generator[TestClient]:
    """Genera un cliente HTTP de pruebas y limpia dependencias al finalizar."""
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_calendar_webhook_invalid_token(client: TestClient) -> None:
    """Valida que peticiones con token de verificación incorrecto sean rechazadas con 401."""
    headers = {
        "X-Goog-Channel-ID": "channel-123",
        "X-Goog-Channel-Token": "token-falso-invalido",
        "X-Goog-Resource-State": "exists",
    }
    response = client.post("/api/calendar/notifications", headers=headers)
    assert response.status_code == 401
    assert "Token de verificación" in response.json()["detail"]


def test_calendar_webhook_sync_handshake(client: TestClient) -> None:
    """Valida que el handshake inicial de Google ('sync') responda 200 OK inmediatamente."""
    headers = {
        "X-Goog-Channel-ID": "channel-123",
        "X-Goog-Channel-Token": settings.GOOGLE_CALENDAR_WEBHOOK_SECRET,
        "X-Goog-Resource-State": "sync",
    }
    response = client.post("/api/calendar/notifications", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_calendar_webhook_exists_enqueues_background(client: TestClient) -> None:
    """Valida que una notificación de cambio ('exists') encole la sincronización y responda 200."""
    headers = {
        "X-Goog-Channel-ID": "channel-123",
        "X-Goog-Channel-Token": settings.GOOGLE_CALENDAR_WEBHOOK_SECRET,
        "X-Goog-Resource-State": "exists",
    }
    with patch(
        "app.shared.calendar.routers.calendar_router._run_background_sync",
        new_callable=AsyncMock,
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
            "app.shared.calendar.services.calendar_sync_service.resolve_coordinator_by_email",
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
