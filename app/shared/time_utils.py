"""Utilidades compartidas para el manejo de fechas y horas en la zona de Santiago."""

import calendar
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


def validate_period_bounds(month: int, year: int) -> None:
    """Valida que el mes y año pertenezcan a los rangos permitidos.

    Args:
        month (int): Mes del periodo (1-12).
        year (int): Año del periodo (2020-2100).

    Raises:
        ValueError: Si el mes no está entre 1 y 12 o el año no está entre 2020 y 2100.
    """
    if month < 1 or month > 12:
        raise ValueError(
            f"Mes inválido ({month}). Debe estar comprendido entre 1 y 12."
        )
    if year < 2020 or year > 2100:
        raise ValueError(
            f"Año inválido ({year}). Debe estar comprendido entre 2020 y 2100."
        )


def compute_month_bounds(month: int, year: int) -> tuple[datetime, datetime]:
    """Calcula las marcas temporales de inicio y fin de mes en zona horaria de Santiago.

    Args:
        month (int): Mes del periodo (1-12).
        year (int): Año del periodo (2020-2100).

    Returns:
        tuple[datetime, datetime]: Inicio (00:00:00) y término (23:59:59.999999) del mes en Santiago.

    Raises:
        ValueError: Si el mes o el año están fuera del rango permitido.
    """
    validate_period_bounds(month, year)
    _, last_day = calendar.monthrange(year, month)
    start_dt = datetime(year, month, 1, 0, 0, 0, tzinfo=SANTIAGO_TZ)
    end_dt = datetime(year, month, last_day, 23, 59, 59, 999999, tzinfo=SANTIAGO_TZ)
    return start_dt, end_dt


def get_previous_month(month: int, year: int) -> tuple[int, int]:
    """Obtiene el par (mes, año) del mes cronológico inmediatamente anterior.

    Args:
        month (int): Mes actual (1-12).
        year (int): Año actual (2020-2100).

    Returns:
        tuple[int, int]: Tupla (mes_anterior, año_anterior).

    Raises:
        ValueError: Si el mes o el año están fuera del rango permitido.
    """
    validate_period_bounds(month, year)
    if month == 1:
        prev_month = 12
        prev_year = year - 1
    else:
        prev_month = month - 1
        prev_year = year
    return prev_month, prev_year
