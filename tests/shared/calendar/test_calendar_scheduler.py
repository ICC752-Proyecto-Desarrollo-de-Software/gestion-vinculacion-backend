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

    from pydantic import SecretStr

    with (
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_URL",
            "https://api.test.cl/calendar/notifications",
        ),
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_SECRET",
            SecretStr("secreto-scheduler"),
        ),
    ):
        await scheduler.start(mock_service)
        mock_service.watch_events.assert_called_once_with(
            callback_url="https://api.test.cl/calendar/notifications",
            token="secreto-scheduler",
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


@pytest.mark.anyio
async def test_scheduler_starts_renew_loop_even_if_initial_register_fails() -> None:
    """Verifica que si falla el registro inicial, el bucle de renovación igual quede activo."""
    from pydantic import SecretStr

    scheduler = CalendarWatchScheduler()
    mock_service = MagicMock()
    mock_service.watch_events.side_effect = RuntimeError("Google Calendar caído")

    with (
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_URL",
            "https://api.test.cl/calendar/notifications",
        ),
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_SECRET",
            SecretStr("secreto-scheduler"),
        ),
    ):
        await scheduler.start(mock_service)
        assert scheduler._loop_task is not None
        assert not scheduler._loop_task.done()
        await scheduler.stop()


def _build_recording_scheduler(call_order: list[str]) -> CalendarWatchScheduler:
    """Construye un scheduler con mocks que registran el orden de registro y detención."""
    scheduler = CalendarWatchScheduler()
    scheduler._calendar_service = MagicMock()
    scheduler._current_channel_id = "old-ch"
    scheduler._current_resource_id = "old-res"

    def _watch_side_effect(**_kwargs: object) -> CalendarWatchResponse:
        call_order.append("register")
        return CalendarWatchResponse(
            channel_id="new-ch",
            resource_id="new-res",
            expiration=None,
        )

    def _stop_side_effect(channel_id: str, _resource_id: str) -> bool:
        call_order.append(f"stop:{channel_id}")
        return True

    scheduler._calendar_service.watch_events.side_effect = _watch_side_effect
    scheduler._calendar_service.stop_watch.side_effect = _stop_side_effect
    return scheduler


@pytest.mark.anyio
async def test_scheduler_renew_registers_new_channel_before_stopping_old() -> None:
    """Verifica que la renovación registre el nuevo canal antes de detener el anterior."""
    import asyncio

    from pydantic import SecretStr

    call_order: list[str] = []
    scheduler = _build_recording_scheduler(call_order)
    sleep_calls = 0

    async def _fake_sleep(_seconds: float) -> None:
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls > 1:
            raise asyncio.CancelledError

    with (
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_URL",
            "https://api.test.cl/calendar/notifications",
        ),
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_SECRET",
            SecretStr("secreto-scheduler"),
        ),
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.asyncio.sleep",
            side_effect=_fake_sleep,
        ),
    ):
        await scheduler._renew_loop(None)

    assert call_order == ["register", "stop:old-ch"]
    assert scheduler._current_channel_id == "new-ch"


@pytest.mark.anyio
async def test_scheduler_retries_after_minimum_wait_on_initial_failure() -> None:
    """Verifica que tras un fallo inicial de registro el bucle espere MINIMUM_WAIT_SECONDS."""
    import asyncio

    from pydantic import SecretStr

    scheduler = CalendarWatchScheduler()
    mock_service = MagicMock()
    mock_service.watch_events.side_effect = RuntimeError("Google Calendar caído")
    sleep_calls: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)
        raise asyncio.CancelledError

    with (
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_URL",
            "https://api.test.cl/calendar/notifications",
        ),
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_SECRET",
            SecretStr("secreto-scheduler"),
        ),
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.asyncio.sleep",
            side_effect=_fake_sleep,
        ),
    ):
        await scheduler.start(mock_service)
        assert scheduler._loop_task is not None
        await scheduler._loop_task
        await scheduler.stop()

    assert sleep_calls == [MINIMUM_WAIT_SECONDS]


@pytest.mark.anyio
async def test_scheduler_consecutive_failures_sleep_minimum_once_per_retry() -> None:
    """Verifica espera mínima única por intento ante fallo en start() y primer reintento."""
    import asyncio

    from pydantic import SecretStr

    scheduler = CalendarWatchScheduler()
    mock_service = MagicMock()
    mock_service.watch_events.side_effect = RuntimeError("Google Calendar caído")
    sleep_calls: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)
        if len(sleep_calls) >= 2:
            raise asyncio.CancelledError

    with (
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_URL",
            "https://api.test.cl/calendar/notifications",
        ),
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.settings.GOOGLE_CALENDAR_WEBHOOK_SECRET",
            SecretStr("secreto-scheduler"),
        ),
        patch(
            "app.shared.calendar.services.calendar_watch_scheduler.asyncio.sleep",
            side_effect=_fake_sleep,
        ),
    ):
        await scheduler.start(mock_service)
        assert scheduler._loop_task is not None
        await scheduler._loop_task
        await scheduler.stop()

    assert sleep_calls == [MINIMUM_WAIT_SECONDS, MINIMUM_WAIT_SECONDS]
    assert mock_service.watch_events.call_count == 2
