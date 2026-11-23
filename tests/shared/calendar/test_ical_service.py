"""Pruebas unitarias para el generador iCalendar RFC 5545 (ICalendarService).

Valida el formato VCALENDAR y VEVENT, plegado de líneas a 75 octetos UTF-8, escape de caracteres
especiales, conversión horaria a UTC (Z) y gestión de campos opcionales como organizador y ubicación.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.shared.calendar.services.ical_service import ICalendarService

SANTIAGO_TZ = ZoneInfo("America/Santiago")


def test_build_event_ics_basic_structure() -> None:
    """Verifica la estructura básica de un archivo VCALENDAR / VEVENT RFC 5545."""
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    end = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)
    stamp = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)

    content = ICalendarService.build_event_ics(
        activity_id="act-123",
        title="Feria Científica",
        start_datetime=start,
        end_datetime=end,
        description="Descripción de prueba",
        location="Gimnasio Olímpico",
        coordinator_name="Carlos Soto",
        coordinator_email="carlos@ufrontera.cl",
        staff_name="Ana Pérez",
        staff_email="ana@ufromail.cl",
        dtstamp=stamp,
    )

    text = content.decode("utf-8")
    assert text.endswith("\r\n")

    # Separador CRLF en todas las líneas
    for line in text.splitlines(keepends=True):
        assert line.endswith("\r\n")

    assert "BEGIN:VCALENDAR\r\n" in text
    assert "PRODID:-//UFRO//Gestion Vinculacion Temprana//ES\r\n" in text
    assert "VERSION:2.0\r\n" in text
    assert "CALSCALE:GREGORIAN\r\n" in text
    assert "METHOD:REQUEST\r\n" in text
    assert "BEGIN:VEVENT\r\n" in text
    assert "UID:act-123@vinculacion.ufrontera.cl\r\n" in text
    assert "DTSTAMP:20261101T100000Z\r\n" in text
    assert "DTSTART:20261110T120000Z\r\n" in text
    assert "DTEND:20261110T150000Z\r\n" in text
    assert "STATUS:CONFIRMED\r\n" in text
    assert "SEQUENCE:0\r\n" in text
    assert "SUMMARY:Feria Científica\r\n" in text
    assert "DESCRIPTION:Descripción de prueba\r\n" in text
    assert "LOCATION:Gimnasio Olímpico\r\n" in text
    assert 'ORGANIZER;CN="Carlos Soto":mailto:carlos@ufrontera.cl\r\n' in text
    unfolded = text.replace("\r\n ", "")
    assert (
        'ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;PARTSTAT=ACCEPTED;CN="Ana Pérez":mailto:ana@ufromail.cl\r\n'
        in unfolded
    )
    assert "END:VEVENT\r\n" in text
    assert "END:VCALENDAR\r\n" in text


def test_build_event_ics_naive_datetime_converts_santiago_to_utc() -> None:
    """Verifica que fechas ingenuas (sin zona) sean interpretadas en America/Santiago y convertidas a UTC."""
    # En Santiago noviembre es horario de verano UTC-3, luego 09:00 Santiago -> 12:00 UTC
    start = datetime(2026, 11, 10, 9, 0)
    end = datetime(2026, 11, 10, 12, 0)

    content = ICalendarService.build_event_ics(
        activity_id="act-naive",
        title="Taller Naive",
        start_datetime=start,
        end_datetime=end,
    )
    text = content.decode("utf-8")
    assert "DTSTART:20261110T120000Z\r\n" in text
    assert "DTEND:20261110T150000Z\r\n" in text


def test_build_event_ics_escaping_special_characters() -> None:
    """Verifica el escape de comas, punto y coma, barras invertidas y saltos de línea."""
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    end = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)

    content = ICalendarService.build_event_ics(
        activity_id="act-esc",
        title="Título con; punto y coma, comas y \\ barras",
        start_datetime=start,
        end_datetime=end,
        description="Línea 1\nLínea 2; con punto y coma, y comas \\ fin.",
        location="Sala A, Edificio B; Piso 2",
    )
    text = content.decode("utf-8")
    assert r"SUMMARY:Título con\; punto y coma\, comas y \\ barras" in text
    assert r"DESCRIPTION:Línea 1\nLínea 2\; con punto y coma\, y comas \\ fin." in text
    assert r"LOCATION:Sala A\, Edificio B\; Piso 2" in text


def test_build_event_ics_line_folding_75_octets() -> None:
    """Verifica que líneas que superen 75 octetos se plieguen con CRLF seguido de un espacio sin romper UTF-8."""
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    end = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)
    long_desc = (
        "Esta es una descripción sumamente extensa con caracteres especiales como programación, diseño y gestión: "
        + ("Laboratorio de ingeniería UFRO. " * 5)
    )

    content = ICalendarService.build_event_ics(
        activity_id="act-fold",
        title="Actividad con descripción larga",
        start_datetime=start,
        end_datetime=end,
        description=long_desc,
    )

    # Cada línea física en el buffer (excluyendo el CRLF) debe medir como máximo 75 octetos
    lines_raw = content.split(b"\r\n")
    for line_bytes in lines_raw:
        assert len(line_bytes) <= 75, (
            f"Línea excede 75 octetos: {len(line_bytes)} bytes"
        )

    # Al desplegar (unfolding: remover CRLF seguido de espacio) se recupera la descripción escapada original
    text = content.decode("utf-8")
    unfolded = text.replace("\r\n ", "")
    assert "Laboratorio de ingeniería UFRO." in unfolded


def test_build_event_ics_optional_fields_and_uid_fallback() -> None:
    """Verifica la omisión de campos opcionales cuando no se proporcionan y el fallback de UID."""
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    end = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)

    content = ICalendarService.build_event_ics(
        activity_id=None,
        title="Sin opcionales",
        start_datetime=start,
        end_datetime=end,
        coordinator_email="coord@ufrontera.cl",
        coordinator_name=None,
        staff_email="staff@ufrontera.cl",
        staff_name=None,
    )
    text = content.decode("utf-8")

    assert "LOCATION:" not in text
    assert "DESCRIPTION:" not in text
    assert "ORGANIZER:mailto:coord@ufrontera.cl\r\n" in text
    unfolded = text.replace("\r\n ", "")
    assert (
        "ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;PARTSTAT=ACCEPTED:mailto:staff@ufrontera.cl\r\n"
        in unfolded
    )
    assert "@vinculacion.ufrontera.cl\r\n" in text
    assert "UID:" in text
