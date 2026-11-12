"""Utilidades compartidas para el manejo de fechas y horas en la zona de Santiago."""

from datetime import datetime
from zoneinfo import ZoneInfo

SANTIAGO_TZ = ZoneInfo("America/Santiago")


def ensure_santiago(value: datetime) -> datetime:
    """Normaliza un datetime a la zona horaria de Santiago.

    Si el valor no tiene zona horaria, se asume que ya está expresado en hora local
    de Santiago; si la tiene, se convierte a dicha zona.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=SANTIAGO_TZ)
    return value.astimezone(SANTIAGO_TZ)


def resolve_academic_period(value: datetime) -> tuple[int, int]:
    """Deriva el año y semestre académico a partir de una fecha en hora de Santiago.

    El primer semestre abarca hasta julio y el segundo desde agosto.
    """
    local = ensure_santiago(value)
    semester = 1 if local.month <= 7 else 2
    return local.year, semester
