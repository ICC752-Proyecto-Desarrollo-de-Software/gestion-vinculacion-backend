"""Pruebas de las utilidades puras de cálculo de traslapes horarios."""

from datetime import UTC, datetime, time
from types import SimpleNamespace

from app.modules.student_staff.services.availability import (
    DayInterval,
    find_overlapping_blocks,
    iter_day_intervals,
)


def _block(
    weekday: int,
    start: time,
    end: time,
    code: str = "MAT101",
    name: str = "Cálculo I",
) -> SimpleNamespace:
    """Construye un bloque compatible con `ClassBlockLike`."""
    return SimpleNamespace(
        block_subject_name=name,
        block_subject_code=code,
        block_weekday=weekday,
        block_start_time=start,
        block_end_time=end,
    )


def test_iter_day_intervals_single_day() -> None:
    """Un rango dentro del mismo día genera un único tramo."""
    intervals = list(
        iter_day_intervals(
            datetime(2026, 11, 10, 10, 0),
            datetime(2026, 11, 10, 12, 30),
        )
    )

    assert intervals == [DayInterval(weekday=2, start_minutes=600, end_minutes=750)]


def test_iter_day_intervals_multiple_days_and_midnight() -> None:
    """Un rango multi-día se divide por día y cubre la medianoche."""
    intervals = list(
        iter_day_intervals(
            datetime(2026, 11, 9, 23, 0),
            datetime(2026, 11, 11, 1, 30),
        )
    )

    assert intervals == [
        DayInterval(weekday=1, start_minutes=1380, end_minutes=1440),
        DayInterval(weekday=2, start_minutes=0, end_minutes=1440),
        DayInterval(weekday=3, start_minutes=0, end_minutes=90),
    ]


def test_iter_day_intervals_ends_at_midnight() -> None:
    """Terminar exactamente a medianoche no genera un tramo del día siguiente."""
    intervals = list(
        iter_day_intervals(
            datetime(2026, 11, 9, 22, 0),
            datetime(2026, 11, 10, 0, 0),
        )
    )

    assert intervals == [DayInterval(weekday=1, start_minutes=1320, end_minutes=1440)]


def test_iter_day_intervals_empty_range() -> None:
    """Un rango vacío no genera tramos."""
    intervals = list(
        iter_day_intervals(
            datetime(2026, 11, 10, 10, 0),
            datetime(2026, 11, 10, 10, 0),
        )
    )

    assert intervals == []


def test_iter_day_intervals_normalizes_utc_to_santiago() -> None:
    """El rango se evalúa en la zona horaria de Santiago."""
    intervals = list(
        iter_day_intervals(
            datetime(2026, 11, 10, 13, 0, tzinfo=UTC),
            datetime(2026, 11, 10, 15, 0, tzinfo=UTC),
        )
    )

    assert intervals == [DayInterval(weekday=2, start_minutes=600, end_minutes=720)]


def test_iter_day_intervals_rounds_seconds_up() -> None:
    """Los segundos del término se redondean hacia arriba en minutos."""
    intervals = list(
        iter_day_intervals(
            datetime(2026, 11, 10, 10, 0),
            datetime(2026, 11, 10, 12, 30, 45),
        )
    )

    assert intervals == [DayInterval(weekday=2, start_minutes=600, end_minutes=751)]


def test_iter_day_intervals_across_dst_fallback() -> None:
    """Cruzar el cambio a horario de invierno no genera bucles ni días duplicados."""
    intervals = list(
        iter_day_intervals(
            datetime(2026, 4, 4, 0, 0),
            datetime(2026, 4, 7, 0, 0),
        )
    )

    assert intervals == [
        DayInterval(weekday=6, start_minutes=0, end_minutes=1440),
        DayInterval(weekday=7, start_minutes=0, end_minutes=1440),
        DayInterval(weekday=1, start_minutes=0, end_minutes=1440),
    ]


def test_iter_day_intervals_across_dst_from_ambiguous_hour() -> None:
    """Un inicio dentro de la hora repetida avanza hasta el día siguiente."""
    intervals = list(
        iter_day_intervals(
            datetime(2026, 4, 4, 23, 30),
            datetime(2026, 4, 5, 23, 30),
        )
    )

    assert intervals == [
        DayInterval(weekday=6, start_minutes=1410, end_minutes=1440),
        DayInterval(weekday=7, start_minutes=0, end_minutes=1410),
    ]


def test_find_overlapping_blocks_detects_partial_overlaps() -> None:
    """Solo se devuelven los bloques que se traslapan con algún tramo."""
    intervals = [DayInterval(weekday=2, start_minutes=600, end_minutes=720)]
    blocks = [
        _block(2, time(9, 0), time(11, 0)),
        _block(2, time(11, 0), time(13, 0)),
        _block(2, time(12, 0), time(13, 0)),
        _block(2, time(8, 0), time(10, 0)),
        _block(1, time(10, 0), time(12, 0)),
    ]

    result = find_overlapping_blocks(blocks, intervals)

    assert result == blocks[:2]


def test_find_overlapping_blocks_ignores_touching_boundaries() -> None:
    """Un bloque que solo toca el borde del tramo no se considera traslape."""
    intervals = [DayInterval(weekday=2, start_minutes=600, end_minutes=720)]
    blocks = [
        _block(2, time(12, 0), time(13, 0)),
        _block(2, time(8, 0), time(10, 0)),
    ]

    assert find_overlapping_blocks(blocks, intervals) == []


def test_find_overlapping_blocks_without_intervals() -> None:
    """Sin tramos no hay traslapes."""
    blocks = [_block(2, time(9, 0), time(11, 0))]

    assert find_overlapping_blocks(blocks, []) == []


def test_find_overlapping_blocks_rounds_block_end_seconds() -> None:
    """El término de un bloque con segundos también se redondea hacia arriba."""
    intervals = [DayInterval(weekday=2, start_minutes=600, end_minutes=720)]
    block = _block(2, time(11, 59, 30), time(12, 30))

    assert find_overlapping_blocks([block], intervals) == [block]
