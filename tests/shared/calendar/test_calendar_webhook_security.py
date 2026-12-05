"""Pruebas de seguridad fail-closed y sincronización en segundo plano del webhook de Google Calendar."""

from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.auth.guards.auth_guard import coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.config import Settings, settings
from app.main import app
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    CalendarTimeoutError,
    CalendarUnavailableError,
    get_calendar_service,
)


@pytest.fixture
def client() -> Generator[TestClient]:
    """Genera un cliente HTTP de pruebas y limpia dependencias al finalizar."""
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_settings_webhook_secret_ci_compatibility() -> None:
    """Valida que Settings instancie sin secreto si no hay webhook URL y lo exija si hay URL."""
    s_ci = Settings(
        _env_file=None,
        GOOGLE_CALENDAR_WEBHOOK_URL=None,
        GOOGLE_CALENDAR_WEBHOOK_SECRET=None,
    )
    assert s_ci.GOOGLE_CALENDAR_WEBHOOK_SECRET is None

    with pytest.raises(ValueError, match="GOOGLE_CALENDAR_WEBHOOK_SECRET"):
        Settings(
            _env_file=None,
            GOOGLE_CALENDAR_WEBHOOK_URL="https://api.test.cl/calendar/notifications",
            GOOGLE_CALENDAR_WEBHOOK_SECRET=None,
        )


def test_calendar_webhook_missing_secret_returns_503(client: TestClient) -> None:
    """Valida fail-closed con 503 si GOOGLE_CALENDAR_WEBHOOK_SECRET no está configurado."""
    with patch.object(settings, "GOOGLE_CALENDAR_WEBHOOK_SECRET", None):
        response = client.post(
            "/api/calendar/notifications",
            headers={"X-Goog-Channel-Token": "cualquiera"},
        )
    assert response.status_code == 503


def test_calendar_webhook_none_token_returns_401_without_logging_secret(
    client: TestClient,
) -> None:
    """Valida que ausencia de X-Goog-Channel-Token responda 401 y no filtre secretos en logs."""
    with (
        patch.object(
            settings, "GOOGLE_CALENDAR_WEBHOOK_SECRET", SecretStr("secreto-real")
        ),
        patch(
            "app.shared.calendar.routers.calendar_router.logger.warning"
        ) as mock_warn,
    ):
        response = client.post(
            "/api/calendar/notifications",
            headers={"X-Goog-Channel-ID": "ch-1", "X-Goog-Resource-State": "exists"},
        )

    assert response.status_code == 401
    mock_warn.assert_called_once()
    assert "secreto-real" not in mock_warn.call_args.args[0]


def test_watch_and_stop_watch_map_504_and_503(client: TestClient) -> None:
    """Valida mapeo de CalendarTimeoutError -> 504 y CalendarUnavailableError -> 503 en watch/stop-watch."""
    mock_coord = FirebaseUserSchema(
        uid="coord-1",
        email="coord@ufrontera.cl",
        name="Coord",
        email_verified=True,
    )
    mock_svc = MagicMock(spec=CalendarService)
    app.dependency_overrides[coordinator_guard] = lambda: mock_coord
    app.dependency_overrides[get_calendar_service] = lambda: mock_svc

    try:
        with patch.object(
            settings, "GOOGLE_CALENDAR_WEBHOOK_SECRET", SecretStr("secreto-real")
        ):
            mock_svc.watch_events.side_effect = CalendarTimeoutError("timeout watch")
            res_watch_504 = client.post(
                "/api/calendar/watch?callback_url=https://api.test.cl/hook"
            )
            assert res_watch_504.status_code == 504

            mock_svc.watch_events.side_effect = CalendarUnavailableError("down")
            res_watch_503 = client.post(
                "/api/calendar/watch?callback_url=https://api.test.cl/hook"
            )
            assert res_watch_503.status_code == 503

        mock_svc.stop_watch.side_effect = CalendarTimeoutError("timeout stop")
        res_stop_504 = client.post(
            "/api/calendar/stop-watch",
            json={"channel_id": "ch-1", "resource_id": "res-1"},
        )
        assert res_stop_504.status_code == 504
    finally:
        app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_run_background_sync_uses_and_persists_sync_token() -> None:
    """Valida que _run_background_sync lea y actualice el sync_token en calendar_state_store."""
    from app.shared.calendar.routers.calendar_router import _run_background_sync
    from app.shared.calendar.services.calendar_state_store import calendar_state_store

    calendar_state_store.set_sync_token("prev-token")
    mock_calendar_service = MagicMock(spec=CalendarService)

    mock_session = AsyncMock()
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_session)
    mock_cm.__aexit__ = AsyncMock(return_value=None)

    mock_sync_svc = MagicMock()
    mock_sync_svc.process_notification = AsyncMock(return_value="next-token-xyz")

    try:
        with (
            patch(
                "app.shared.calendar.routers.calendar_router.SessionLocal",
                return_value=mock_cm,
            ),
            patch(
                "app.shared.calendar.routers.calendar_router.CalendarSyncService",
                return_value=mock_sync_svc,
            ),
        ):
            await _run_background_sync(mock_calendar_service)

        mock_sync_svc.process_notification.assert_awaited_once_with(
            sync_token="prev-token"
        )
        assert calendar_state_store.get_sync_token() == "next-token-xyz"
    finally:
        calendar_state_store.clear()
