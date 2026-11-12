"""Pruebas unitarias para el planificador y ciclo de vida de Google Calendar Watch.

Valida la suscripción periódica al canal de notificaciones push de Google Calendar,
su detención controlada al apagar la aplicación y el algoritmo dinámico de intervalo de renovación.
"""

import time
from unittest.mock import MagicMock, patch

import pytest

from app.shared.calendar.schemas.calendar_schema import CalendarWatchResponse
from app.shared.calendar.services.calendar_watch_scheduler import (
    DEFAULT_RENEWAL_INTERVAL_SECONDS,
    MINIMUM_WAIT_SECONDS,
    CalendarWatchScheduler,
    _calculate_sleep_duration,
)


@pytest.mark.anyio
async def test_scheduler_skips_when_no_webhook_url() -> None:
    """Verifica que si no hay GOOGLE_CALENDAR_WEBHOOK_URL configurado no se intente la suscripción."""
    scheduler = CalendarWatchScheduler()
    mock_service = MagicMock()

    with patch(
        "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_URL",
        None,
    ):
        await scheduler.start(mock_service)
        mock_service.watch_events.assert_not_called()
        assert scheduler._current_channel_id is None
        await scheduler.stop()


@pytest.mark.anyio
async def test_scheduler_subscribes_and_stops_cleanly() -> None:
    """Verifica que se suscriba con URL configurada y se detenga correctamente en el apagado."""
    scheduler = CalendarWatchScheduler()
    mock_service = MagicMock()
    mock_service.watch_events.return_value = CalendarWatchResponse(
        channel_id="channel-123",
        resource_id="res-456",
        expiration="1730000000",
    )
    mock_service.stop_watch.return_value = True

    with patch(
        "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_URL",
        "https://api.test.cl/calendar/notifications",
    ):
        await scheduler.start(mock_service)
        mock_service.watch_events.assert_called_once_with(
            callback_url="https://api.test.cl/calendar/notifications",
            token="default_webhook_secret_change_in_production",
        )
        assert scheduler._current_channel_id == "channel-123"

        # Detener
        await scheduler.stop()
        mock_service.stop_watch.assert_called_once_with("channel-123", "res-456")
        assert scheduler._current_channel_id is None


def test_calculate_sleep_duration_dynamic() -> None:
    """Valida el cálculo dinámico del tiempo de espera descontando 24 horas a la expiración."""
    # 1. Fallback cuando es None o inválido
    assert _calculate_sleep_duration(None) == DEFAULT_RENEWAL_INTERVAL_SECONDS
    assert (
        _calculate_sleep_duration("invalid-timestamp")
        == DEFAULT_RENEWAL_INTERVAL_SECONDS
    )

    # 2. Expiración a 4 días en el futuro (debe esperar 4 días - 1 día = 3 días)
    future_ms = str(int((time.time() + 4 * 24 * 3600) * 1000))
    duration = _calculate_sleep_duration(future_ms)
    expected = 3 * 24 * 3600
    assert abs(duration - expected) < 5  # Tolerancia de 5 segundos

    # 3. Expiración muy cercana o pasada debe retornar mínimo seguro
    past_ms = str(int((time.time() - 100) * 1000))
    assert _calculate_sleep_duration(past_ms) == MINIMUM_WAIT_SECONDS
