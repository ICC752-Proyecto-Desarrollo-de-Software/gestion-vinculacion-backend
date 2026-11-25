"""Pruebas unitarias para el generador iCalendar RFC 5545 (ICalendarService).

Valida el formato VCALENDAR y VEVENT, plegado de líneas a 75 octetos UTF-8, escape de caracteres
especiales, conversión horaria a UTC (Z) y gestión de campos opcionales como organizador y ubicación.
"""

from datetime import UTC, datetime

import pytest

from app.shared.calendar.services.ical_service import ICalendarService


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
    assert "METHOD:PUBLISH\r\n" in text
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
        'ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;CN="Ana Pérez":mailto:ana@ufromail.cl\r\n'
        in unfolded
    )
    assert "PARTSTAT=" not in unfolded
    assert "RSVP=" not in unfolded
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
        "ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT:mailto:staff@ufrontera.cl\r\n"
        in unfolded
    )
    assert "PARTSTAT=" not in unfolded
    assert "RSVP=" not in unfolded
    assert "@vinculacion.ufrontera.cl\r\n" in text
    assert "UID:" in text


def test_build_event_ics_organizer_publish_vs_request() -> None:
    """Verifica el comportamiento de ORGANIZER según método PUBLISH (0..1) y REQUEST (obligatorio)."""
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    end = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)

    publish_bytes = ICalendarService.build_event_ics(
        activity_id="act-pub",
        title="Evento Publish",
        start_datetime=start,
        end_datetime=end,
        coordinator_email=None,
        method="PUBLISH",
    )
    publish_text = publish_bytes.decode("utf-8")
    assert "METHOD:PUBLISH\r\n" in publish_text
    assert "ORGANIZER" not in publish_text

    with pytest.raises(ValueError, match="coordinator_email"):
        ICalendarService.build_event_ics(
            activity_id="act-req-missing",
            title="Evento Request Sin Org",
            start_datetime=start,
            end_datetime=end,
            coordinator_email=None,
            method="REQUEST",
        )

    with pytest.raises(ValueError, match="coordinator_email"):
        ICalendarService.build_event_ics(
            activity_id="act-req-blank",
            title="Evento Request Blanco",
            start_datetime=start,
            end_datetime=end,
            coordinator_email=" \r\n ",
            method="REQUEST",
        )

    request_bytes = ICalendarService.build_event_ics(
        activity_id="act-req-ok",
        title="Evento Request",
        start_datetime=start,
        end_datetime=end,
        coordinator_email="coord@ufrontera.cl",
        method="REQUEST",
    )
    request_text = request_bytes.decode("utf-8")
    assert "METHOD:REQUEST\r\n" in request_text
    assert "ORGANIZER:mailto:coord@ufrontera.cl\r\n" in request_text


def test_build_event_ics_sequence_validation() -> None:
    """Verifica la emisión de SEQUENCE y el rechazo de valores negativos."""
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    end = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)

    content = ICalendarService.build_event_ics(
        activity_id="act-seq",
        title="Evento Secuencia",
        start_datetime=start,
        end_datetime=end,
        sequence=3,
    )
    assert "SEQUENCE:3\r\n" in content.decode("utf-8")

    with pytest.raises(ValueError, match="sequence"):
        ICalendarService.build_event_ics(
            activity_id="act-seq-neg",
            title="Evento Secuencia Negativa",
            start_datetime=start,
            end_datetime=end,
            sequence=-1,
        )


def test_build_event_ics_crlf_injection_sanitized() -> None:
    """Verifica que los saltos CR/LF en entradas no inyecten propiedades iCalendar."""
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    end = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)

    content = ICalendarService.build_event_ics(
        activity_id="act-1\r\nX-EVIL:1",
        title="Taller\r\nX-INJECT:boom",
        start_datetime=start,
        end_datetime=end,
        location="Sala 1\nX-LOC:bad\r2",
        coordinator_name="Coord\r\nX-COORD:bad",
        coordinator_email="coord\r\n@ufrontera.cl",
        staff_name="Staff\nX-STAFF:bad",
        staff_email="staff\r\n@ufromail.cl",
    )
    unfolded = content.decode("utf-8").replace("\r\n ", "")
    lines = [line for line in unfolded.split("\r\n") if line]

    assert not any(
        line.startswith(("X-EVIL:", "X-INJECT:", "X-LOC:", "X-COORD:", "X-STAFF:"))
        for line in lines
    )
    assert "UID:act-1X-EVIL:1@vinculacion.ufrontera.cl" in lines
    assert "SUMMARY:Taller X-INJECT:boom" in lines
    assert "LOCATION:Sala 1 X-LOC:bad 2" in lines
    assert 'ORGANIZER;CN="Coord^nX-COORD:bad":mailto:coord@ufrontera.cl' in lines
    assert (
        'ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;CN="Staff^nX-STAFF:bad":mailto:staff@ufromail.cl'
        in lines
    )

    fallback_uid = ICalendarService.build_event_ics(
        activity_id=" \r\n ",
        title="UID fallback",
        start_datetime=start,
        end_datetime=end,
    ).decode("utf-8")
    assert "UID:@vinculacion.ufrontera.cl" not in fallback_uid


def test_build_event_ics_rfc6868_cn_escaping() -> None:
    """Verifica el escapado RFC 6868 (^, \", \\n y \\r) en el parámetro CN."""
    start = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    end = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)

    content = ICalendarService.build_event_ics(
        activity_id="act-rfc6868",
        title="Escapado CN",
        start_datetime=start,
        end_datetime=end,
        coordinator_name='Coord ^ "Uno"\r\nDos\rTres',
        coordinator_email="coord@ufrontera.cl",
        staff_name='Staff ^ "Dos"\nTres\rCuatro',
        staff_email="staff@ufromail.cl",
    )
    unfolded = content.decode("utf-8").replace("\r\n ", "")
    assert (
        "ORGANIZER;CN=\"Coord ^^ ^'Uno^'^nDosTres\":mailto:coord@ufrontera.cl\r\n"
        in unfolded
    )
    assert (
        "ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;CN=\"Staff ^^ ^'Dos^'^nTresCuatro\":mailto:staff@ufromail.cl\r\n"
        in unfolded
    )
