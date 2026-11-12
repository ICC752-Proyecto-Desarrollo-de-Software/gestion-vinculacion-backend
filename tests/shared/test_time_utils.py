"""Pruebas unitarias para utilidades compartidas de fechas y horas (time_utils)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.shared.time_utils import (
    SANTIAGO_TZ,
    compute_month_bounds,
    ensure_santiago,
    get_previous_month,
    resolve_academic_period,
    validate_period_bounds,
)


def test_compute_month_bounds_regular_month() -> None:
    """Verifica el cálculo de límites para un mes regular (30 días)."""
    start_dt, end_dt = compute_month_bounds(9, 2026)

    assert start_dt == datetime(2026, 9, 1, 0, 0, 0, tzinfo=SANTIAGO_TZ)
    assert end_dt == datetime(2026, 9, 30, 23, 59, 59, 999999, tzinfo=SANTIAGO_TZ)
    assert start_dt.tzinfo == SANTIAGO_TZ
    assert end_dt.tzinfo == SANTIAGO_TZ


def test_compute_month_bounds_leap_year_february() -> None:
    """Verifica el cálculo de límites para febrero en año bisiesto (29 días)."""
    start_dt, end_dt = compute_month_bounds(2, 2024)

    assert start_dt == datetime(2024, 2, 1, 0, 0, 0, tzinfo=SANTIAGO_TZ)
    assert end_dt == datetime(2024, 2, 29, 23, 59, 59, 999999, tzinfo=SANTIAGO_TZ)


def test_compute_month_bounds_non_leap_year_february() -> None:
    """Verifica el cálculo de límites para febrero en año no bisiesto (28 días)."""
    start_dt, end_dt = compute_month_bounds(2, 2026)

    assert start_dt == datetime(2026, 2, 1, 0, 0, 0, tzinfo=SANTIAGO_TZ)
    assert end_dt == datetime(2026, 2, 28, 23, 59, 59, 999999, tzinfo=SANTIAGO_TZ)


def test_compute_month_bounds_invalid_parameters() -> None:
    """Comprueba que se rechacen meses y años fuera de rango con ValueError."""
    with pytest.raises(ValueError, match="Mes inválido"):
        compute_month_bounds(0, 2026)

    with pytest.raises(ValueError, match="Mes inválido"):
        compute_month_bounds(13, 2026)

    with pytest.raises(ValueError, match="Año inválido"):
        compute_month_bounds(5, 2019)

    with pytest.raises(ValueError, match="Año inválido"):
        compute_month_bounds(5, 2101)


def test_get_previous_month_regular() -> None:
    """Verifica la transición de un mes estándar dentro del mismo año."""
    prev_month, prev_year = get_previous_month(8, 2026)
    assert prev_month == 7
    assert prev_year == 2026


def test_get_previous_month_january_transition() -> None:
    """Verifica la transición anual desde enero hacia diciembre del año anterior."""
    prev_month, prev_year = get_previous_month(1, 2026)
    assert prev_month == 12
    assert prev_year == 2025


def test_get_previous_month_invalid_parameters() -> None:
    """Comprueba que get_previous_month rechace rangos inválidos."""
    with pytest.raises(ValueError, match="Mes inválido"):
        get_previous_month(0, 2026)

    with pytest.raises(ValueError, match="Mes inválido"):
        get_previous_month(13, 2026)

    with pytest.raises(ValueError, match="Año inválido"):
        get_previous_month(6, 2018)

    with pytest.raises(ValueError, match="Año inválido"):
        get_previous_month(6, 2105)


def test_validate_period_bounds() -> None:
    """Verifica la validación pura de límites temporales."""
    # Valido no lanza error
    validate_period_bounds(1, 2026)
    validate_period_bounds(12, 2026)

    with pytest.raises(ValueError, match="Mes inválido"):
        validate_period_bounds(0, 2026)

    with pytest.raises(ValueError, match="Año inválido"):
        validate_period_bounds(1, 2019)


def test_ensure_santiago_naive_and_aware() -> None:
    """Verifica la normalización con y sin zona horaria."""
    naive_dt = datetime(2026, 5, 10, 14, 30)
    localized = ensure_santiago(naive_dt)
    assert localized.tzinfo == SANTIAGO_TZ

    utc_dt = datetime(2026, 5, 10, 14, 30, tzinfo=ZoneInfo("UTC"))
    converted = ensure_santiago(utc_dt)
    assert converted.tzinfo == SANTIAGO_TZ


def test_resolve_academic_period() -> None:
    """Verifica la resolución de semestre académico 1 y 2."""
    first_sem = datetime(2026, 6, 15, 10, 0)
    year, sem = resolve_academic_period(first_sem)
    assert year == 2026
    assert sem == 1

    second_sem = datetime(2026, 8, 1, 10, 0)
    year, sem = resolve_academic_period(second_sem)
    assert year == 2026
    assert sem == 2
