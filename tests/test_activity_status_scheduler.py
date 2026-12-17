"""Pruebas unitarias para ActivityStatusScheduler y el cálculo horario a las *:01.

Valida el cálculo determinista de tiempo de espera hacia el próximo minuto 1 de una hora
en Santiago de Chile (America/Santiago), así como el ciclo de vida de la tarea de fondo
y la ejecución periódica de sincronización de estados.
"""

import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.modules.activities.services.activity_status_scheduler import (
    ActivityStatusScheduler,
    compute_seconds_until_next_minute_one,
)
from app.shared.time_utils import SANTIAGO_TZ


def test_compute_seconds_until_next_minute_one_exact_minute_zero() -> None:
    """Valida que a las 14:00:00 se calculen exactamente 60 segundos hasta las 14:01:00."""
    now = datetime(2026, 11, 18, 14, 0, 0, tzinfo=SANTIAGO_TZ)
    seconds = compute_seconds_until_next_minute_one(now)
    assert seconds == 60.0


def test_compute_seconds_until_next_minute_one_exact_minute_one() -> None:
    """Valida que en el minuto 1 exacto (14:01:00) se calcule una hora completa (3600s) hasta 15:01:00."""
    now = datetime(2026, 11, 18, 14, 1, 0, tzinfo=SANTIAGO_TZ)
    seconds = compute_seconds_until_next_minute_one(now)
    assert seconds == 3600.0


def test_compute_seconds_until_next_minute_one_intermediate_minute() -> None:
    """Valida que a las 14:35:45 se calculen 1515 segundos hasta las 15:01:00."""
    now = datetime(2026, 11, 18, 14, 35, 45, tzinfo=SANTIAGO_TZ)
    seconds = compute_seconds_until_next_minute_one(now)
    # 24 minutos y 15 segundos = 24*60 + 15 = 1455 + 60 = 1515 segundos
    assert seconds == 1515.0


def test_compute_seconds_until_next_minute_one_midnight_transition() -> None:
    """Valida que a las 23:55:00 se calculen 360 segundos hasta las 00:01:00 del día siguiente."""
    now = datetime(2026, 11, 18, 23, 55, 0, tzinfo=SANTIAGO_TZ)
    seconds = compute_seconds_until_next_minute_one(now)
    # 5 minutos para medianoche + 1 minuto = 6 minutos = 360 segundos
    assert seconds == 360.0


def test_compute_seconds_until_next_minute_one_year_end_transition() -> None:
    """Valida la transición de fin de año calculando el instante 00:01:00 del 1 de enero."""
    now = datetime(2026, 12, 31, 23, 59, 0, tzinfo=SANTIAGO_TZ)
    seconds = compute_seconds_until_next_minute_one(now)
    assert seconds == 120.0


def test_compute_seconds_until_next_minute_one_naive_datetime() -> None:
    """Valida que una fecha sin tzinfo sea normalizada correctamente a Santiago."""
    naive_dt = datetime(2026, 11, 18, 14, 0, 0)
    seconds = compute_seconds_until_next_minute_one(naive_dt)
    assert seconds == 60.0


def test_compute_seconds_until_next_minute_one_default_now() -> None:
    """Valida que sin parámetros se use la hora actual y retorne un float positivo <= 3600."""
    seconds = compute_seconds_until_next_minute_one()
    assert isinstance(seconds, float)
    assert 0.0 <= seconds <= 3600.0


@pytest.mark.anyio
async def test_scheduler_sync_expired_activities_with_updates() -> None:
    """Valida que sync_expired_activities ejecute la actualización y retorne el conteo."""
    mock_session = AsyncMock()
    mock_session_factory = MagicMock()
    mock_session_factory.return_value.__aenter__.return_value = mock_session
    mock_session_factory.return_value.__aexit__.return_value = None

    scheduler = ActivityStatusScheduler(session_factory=mock_session_factory)

    with patch(
        "app.modules.activities.services.activity_status_scheduler.ActivityRepository"
    ) as mock_repo_class:
        mock_repo_instance = AsyncMock()
        mock_repo_instance.update_expired_activities_status.return_value = 5
        mock_repo_class.return_value = mock_repo_instance

        updated = await scheduler.sync_expired_activities()

        assert updated == 5
        mock_repo_instance.update_expired_activities_status.assert_awaited_once()


@pytest.mark.anyio
async def test_scheduler_sync_expired_activities_zero_updates() -> None:
    """Valida que sync_expired_activities retorne 0 cuando no hay registros vencidos."""
    mock_session = AsyncMock()
    mock_session_factory = MagicMock()
    mock_session_factory.return_value.__aenter__.return_value = mock_session
    mock_session_factory.return_value.__aexit__.return_value = None

    scheduler = ActivityStatusScheduler(session_factory=mock_session_factory)

    with patch(
        "app.modules.activities.services.activity_status_scheduler.ActivityRepository"
    ) as mock_repo_class:
        mock_repo_instance = AsyncMock()
        mock_repo_instance.update_expired_activities_status.return_value = 0
        mock_repo_class.return_value = mock_repo_instance

        updated = await scheduler.sync_expired_activities()

        assert updated == 0
        mock_repo_instance.update_expired_activities_status.assert_awaited_once()


@pytest.mark.anyio
async def test_scheduler_start_stop_lifecycle() -> None:
    """Valida el ciclo de vida completo de inicio, detección de duplicados y detención limpia."""
    scheduler = ActivityStatusScheduler()

    # Iniciar
    with patch.object(scheduler, "_run_loop", new_callable=AsyncMock) as mock_run_loop:
        mock_run_loop.side_effect = asyncio.CancelledError
        await scheduler.start()
        assert scheduler._loop_task is not None
        assert not scheduler._loop_task.done()

        # Intentar iniciar de nuevo mientras está activo (idempotente / no duplica tarea)
        existing_task = scheduler._loop_task
        await scheduler.start()
        assert scheduler._loop_task is existing_task

        # Detener
        await scheduler.stop()
        assert scheduler._loop_task is None


@pytest.mark.anyio
async def test_scheduler_run_loop_handles_cancellation() -> None:
    """Valida que _run_loop termine sin propagar error ante asyncio.CancelledError."""
    scheduler = ActivityStatusScheduler()

    with (
        patch(
            "app.modules.activities.services.activity_status_scheduler.compute_seconds_until_next_minute_one",
            return_value=3600.0,
        ),
        patch("asyncio.sleep", side_effect=asyncio.CancelledError),
    ):
        # No debe lanzar excepción
        await scheduler._run_loop()


@pytest.mark.anyio
async def test_scheduler_run_loop_executes_sync() -> None:
    """Valida que _run_loop invoque sync_expired_activities tras el tiempo de espera."""
    scheduler = ActivityStatusScheduler()

    call_count = 0

    async def mock_sleep(_duration: float) -> None:
        nonlocal call_count
        call_count += 1
        if call_count >= 2:
            raise asyncio.CancelledError

    with (
        patch(
            "app.modules.activities.services.activity_status_scheduler.compute_seconds_until_next_minute_one",
            return_value=1.0,
        ),
        patch("asyncio.sleep", side_effect=mock_sleep),
        patch.object(
            scheduler, "sync_expired_activities", new_callable=AsyncMock
        ) as mock_sync,
    ):
        await scheduler._run_loop()
        assert mock_sync.await_count >= 1
