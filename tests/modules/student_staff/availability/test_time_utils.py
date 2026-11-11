"""Pruebas para las utilidades compartidas de fecha y hora."""

from datetime import UTC, datetime, timedelta

from app.shared.time_utils import (
    SANTIAGO_TZ,
    ensure_santiago,
    resolve_academic_period,
)


def test_ensure_santiago_assigns_zone_to_naive_datetime() -> None:
    """Un datetime sin zona se interpreta como hora local de Santiago."""
    naive = datetime(2026, 11, 10, 10, 0)

    result = ensure_santiago(naive)

    assert result.tzinfo is SANTIAGO_TZ
    assert result.hour == 10


def test_ensure_santiago_converts_aware_datetime() -> None:
    """Un datetime UTC se convierte al horario de verano de Santiago (UTC-3)."""
    utc = datetime(2026, 11, 10, 13, 0, tzinfo=UTC)

    result = ensure_santiago(utc)

    assert result.tzinfo is SANTIAGO_TZ
    assert result.hour == 10
    assert result.utcoffset() == timedelta(hours=-3)


def test_ensure_santiago_converts_winter_offset() -> None:
    """En invierno Santiago usa UTC-4."""
    utc = datetime(2026, 8, 15, 12, 0, tzinfo=UTC)

    result = ensure_santiago(utc)

    assert result.hour == 8
    assert result.utcoffset() == timedelta(hours=-4)


def test_ensure_santiago_keeps_santiago_datetime() -> None:
    """Un datetime que ya está en Santiago no cambia de instante."""
    local = datetime(2026, 11, 10, 10, 0, tzinfo=SANTIAGO_TZ)

    assert ensure_santiago(local) == local


def test_resolve_academic_period_july_is_first_semester() -> None:
    """Julio pertenece al primer semestre."""
    assert resolve_academic_period(datetime(2026, 7, 31, 23, 0)) == (2026, 1)


def test_resolve_academic_period_august_is_second_semester() -> None:
    """Agosto inicia el segundo semestre."""
    assert resolve_academic_period(datetime(2026, 8, 1, 0, 0)) == (2026, 2)


def test_resolve_academic_period_uses_santiago_date() -> None:
    """El periodo se deriva de la fecha local, no de la fecha UTC."""
    # 2026-08-01 02:00 UTC equivale a 2026-07-31 22:00 en Santiago (UTC-4).
    assert resolve_academic_period(datetime(2026, 8, 1, 2, 0, tzinfo=UTC)) == (
        2026,
        1,
    )


def test_resolve_academic_period_crosses_year_in_santiago() -> None:
    """Un instante UTC de enero puede seguir siendo diciembre en Santiago."""
    # 2026-01-01 02:00 UTC equivale a 2025-12-31 23:00 en Santiago (UTC-3).
    assert resolve_academic_period(datetime(2026, 1, 1, 2, 0, tzinfo=UTC)) == (
        2025,
        2,
    )
