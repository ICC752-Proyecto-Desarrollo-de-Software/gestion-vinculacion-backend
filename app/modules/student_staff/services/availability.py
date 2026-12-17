"""Utilidades puras para calcular traslapes de disponibilidad horaria."""

from collections.abc import Iterable, Iterator
from datetime import datetime, time, timedelta
from typing import NamedTuple, Protocol

from app.shared.time_utils import ensure_santiago


class DayInterval(NamedTuple):
    """Tramo de un rango de tiempo dentro de un día local.

    Attributes:
        weekday: Día de la semana ISO 8601 (1: lunes, 7: domingo).
        start_minutes: Minutos desde la medianoche en que comienza el tramo.
        end_minutes: Minutos desde la medianoche en que termina el tramo (máximo 1440).
    """

    weekday: int
    start_minutes: int
    end_minutes: int


class ClassBlockLike(Protocol):
    """Contrato mínimo de un bloque de clase para calcular traslapes."""

    block_weekday: int
    block_start_time: time
    block_end_time: time


def _start_minutes(value: time) -> int:
    """Convierte una hora en minutos desde la medianoche (truncando segundos)."""
    return value.hour * 60 + value.minute


def _end_minutes(value: time) -> int:
    """Convierte una hora de término en minutos, redondeando hacia arriba."""
    minutes = value.hour * 60 + value.minute
    if value.second or value.microsecond:
        minutes += 1
    return minutes


def iter_day_intervals(start: datetime, end: datetime) -> Iterator[DayInterval]:
    """Divide un rango en tramos por día local expresados en minutos desde medianoche.

    Soporta rangos que abarcan varios días y que cruzan la medianoche. Las fechas se
    normalizan a la zona horaria de Santiago antes de calcular los tramos.
    """
    local_start = ensure_santiago(start)
    local_end = ensure_santiago(end)

    current = local_start
    while current < local_end:
        day_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
        next_day = day_start + timedelta(days=1)
        segment_end = min(local_end, next_day)

        if segment_end == next_day:
            end_minutes = 24 * 60
        else:
            end_minutes = _end_minutes(segment_end.time())

        yield DayInterval(
            weekday=current.isoweekday(),
            start_minutes=_start_minutes(current.time()),
            end_minutes=end_minutes,
        )
        current = segment_end


def find_overlapping_blocks[BlockT: ClassBlockLike](
    blocks: Iterable[BlockT], intervals: Iterable[DayInterval]
) -> list[BlockT]:
    """Devuelve los bloques que se traslapan con al menos uno de los tramos indicados."""
    intervals_by_weekday: dict[int, list[DayInterval]] = {}
    for interval in intervals:
        intervals_by_weekday.setdefault(interval.weekday, []).append(interval)

    overlapping: list[BlockT] = []
    for block in blocks:
        block_start = _start_minutes(block.block_start_time)
        block_end = _end_minutes(block.block_end_time)
        for interval in intervals_by_weekday.get(block.block_weekday, []):
            if (
                block_start < interval.end_minutes
                and block_end > interval.start_minutes
            ):
                overlapping.append(block)
                break
    return overlapping
