"""Utilidades compartidas para el manejo de fechas y horas en la zona de Santiago."""

import calendar
from datetime import date, datetime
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


def validate_date_range(start_date: date | None, end_date: date | None) -> None:
    """Valida la consistencia de un rango de fechas opcional.

    Args:
        start_date (date | None): Fecha inicial o None.
        end_date (date | None): Fecha final o None.

    Raises:
        ValueError: Si se provee solo uno de los dos límites.
        ValueError: Si start_date > end_date.
    """
    if (start_date is None and end_date is not None) or (
        start_date is not None and end_date is None
    ):
        raise ValueError(
            "Debe proporcionar ambos parámetros ('start_date' y 'end_date') o ninguno."
        )
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError(
            "La fecha inicial ('start_date') no puede ser posterior a la fecha final ('end_date')."
        )


def compute_range_bounds(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    """Convierte un rango de fechas en marcas de tiempo con zona horaria de Santiago.

    Args:
        start_date (date): Fecha de inicio (inclusiva).
        end_date (date): Fecha de término (inclusiva).

    Returns:
        tuple[datetime, datetime]: Inicio (00:00:00) y término (23:59:59.999999) en Santiago.
    """
    start_dt = datetime(
        start_date.year, start_date.month, start_date.day, 0, 0, 0, tzinfo=SANTIAGO_TZ
    )
    end_dt = datetime(
        end_date.year,
        end_date.month,
        end_date.day,
        23,
        59,
        59,
        999999,
        tzinfo=SANTIAGO_TZ,
    )
    return start_dt, end_dt


def resolve_report_period_bounds(
    month: int,
    year: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[datetime, datetime, date, date]:
    """Resuelve las marcas temporales e intervalo de fechas efectivo para reportería.

    Si start_date y end_date son None, deriva el rango a partir del mes contable completo.
    Si se proveen fechas personalizadas, las valida y las convierte en límites temporales.

    Args:
        month (int): Mes contable (1-12).
        year (int): Año contable (2020-2100).
        start_date (date | None): Fecha inicial opcional.
        end_date (date | None): Fecha de término opcional.

    Returns:
        tuple[datetime, datetime, date, date]: (start_dt, end_dt, effective_start_date, effective_end_date).

    Raises:
        ValueError: Si el mes/año son inválidos o el rango de fechas es inconsistente.
    """
    validate_period_bounds(month, year)
    if start_date is None and end_date is None:
        start_dt, end_dt = compute_month_bounds(month, year)
        return start_dt, end_dt, start_dt.date(), end_dt.date()

    validate_date_range(start_date, end_date)
    assert start_date is not None and end_date is not None
    start_dt, end_dt = compute_range_bounds(start_date, end_date)
    return start_dt, end_dt, start_date, end_date
