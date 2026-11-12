"""Pruebas del parser de horarios (.xlsx y exportaciones HTML de Intranet)."""

import io
from datetime import time
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from app.modules.student_staff.services.schedule_service import (
    OLE_SIGNATURE,
    ScheduleService,
)


def _xlsx_bytes(rows: list[list[object]]) -> bytes:
    """Construye un archivo .xlsx en memoria a partir de filas."""
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _service() -> ScheduleService:
    """Instancia del servicio; el parser no usa la sesión."""
    return ScheduleService(AsyncMock())


def test_parse_flat_xlsx_table() -> None:
    """Una tabla plana de 5 columnas se convierte en bloques."""
    data = _xlsx_bytes(
        [
            ["Asignatura", "Código", "Día", "Inicio", "Fin"],
            ["Cálculo I", "MAT101", 1, "08:00", "09:30"],
            ["Álgebra", "MAT102", 3, "10:00", "11:30"],
        ]
    )

    blocks = _service().parse_excel_schedule(data)

    assert len(blocks) == 2
    assert blocks[0].block_subject_name == "Cálculo I"
    assert blocks[0].block_subject_code == "MAT101"
    assert blocks[0].block_weekday == 1
    assert blocks[0].block_start_time == time(8, 0)
    assert blocks[0].block_end_time == time(9, 30)
    assert blocks[1].block_weekday == 3


def test_parse_ufro_intranet_grid_xlsx() -> None:
    """La grilla semanal de la Intranet se detecta por sus encabezados de días."""
    data = _xlsx_bytes(
        [
            ["Hora", "Sala", "LUNES", "MARTES", "MIÉRCOLES"],
            ["08:00 - 09:30", "", "MAT101\nCálculo I", "", ""],
            ["10:00 - 11:30", "", "", "FIS101\nFísica", ""],
        ]
    )

    blocks = _service().parse_excel_schedule(data)

    assert len(blocks) == 2
    assert blocks[0].block_weekday == 1
    assert blocks[0].block_subject_code == "MAT101"
    assert blocks[0].block_subject_name == "Cálculo I"
    assert blocks[0].block_start_time == time(8, 0)
    assert blocks[0].block_end_time == time(9, 30)
    assert blocks[1].block_weekday == 2
    assert blocks[1].block_subject_code == "FIS101"


def test_parse_html_table_utf8() -> None:
    """Una tabla HTML en UTF-8 se procesa como tabla plana."""
    html = (
        "<table>"
        "<tr><th>Asignatura</th><th>Código</th><th>Día</th>"
        "<th>Inicio</th><th>Fin</th></tr>"
        "<tr><td>Cálculo I</td><td>MAT101</td><td>1</td>"
        "<td>08:00</td><td>09:30</td></tr>"
        "</table>"
    ).encode()

    blocks = _service().parse_excel_schedule(html)

    assert len(blocks) == 1
    assert blocks[0].block_subject_name == "Cálculo I"


def test_parse_html_table_latin1_fallback() -> None:
    """Si el archivo no es UTF-8 válido se intenta latin-1."""
    html = (
        "<table>"
        "<tr><td>Asignatura</td><td>Código</td><td>Día</td>"
        "<td>Inicio</td><td>Fin</td></tr>"
        "<tr><td>Álgebra</td><td>MAT102</td><td>2</td>"
        "<td>10:00</td><td>11:30</td></tr>"
        "</table>"
    ).encode("latin-1")

    blocks = _service().parse_excel_schedule(html)

    assert len(blocks) == 1
    assert blocks[0].block_subject_name == "Álgebra"


def test_parse_rejects_binary_xls() -> None:
    """Los .xls binarios (OLE) se rechazan con un mensaje claro."""
    with pytest.raises(HTTPException) as exc:
        _service().parse_excel_schedule(OLE_SIGNATURE + b"\x00" * 10)

    assert exc.value.status_code == 400
    assert "xls" in exc.value.detail.lower()


def test_parse_rejects_content_without_table() -> None:
    """Un contenido sin tabla ni libro válido se rechaza."""
    with pytest.raises(HTTPException) as exc:
        _service().parse_excel_schedule(b"texto sin tabla")

    assert exc.value.status_code == 400
    assert "no contiene datos" in exc.value.detail.lower()


def test_parse_rejects_table_without_blocks() -> None:
    """Una tabla sin filas de datos no produce bloques."""
    with pytest.raises(HTTPException) as exc:
        _service().parse_excel_schedule(b"<table><tr><td>Asignatura</td></tr></table>")

    assert exc.value.status_code == 400
    assert "no se encontraron bloques" in exc.value.detail.lower()


def test_parse_rejects_corrupt_xlsx() -> None:
    """Un archivo con firma ZIP pero inválido se rechaza."""
    with pytest.raises(HTTPException) as exc:
        _service().parse_excel_schedule(b"PK\x03\x04datos invalidos")

    assert exc.value.status_code == 400


def test_parse_ufro_intranet_grid_html_latin1_with_accents() -> None:
    """Grilla semanal HTML en latin-1 conserva bloques de Miércoles y Sábado."""
    html = """
    <table>
      <tr>
        <th>Periodo</th>
        <th>Lunes</th>
        <th>Martes</th>
        <th>Miércoles</th>
        <th>Jueves</th>
        <th>Viernes</th>
        <th>Sábado</th>
      </tr>
      <tr>
        <td>3º<br>10:50<br>11:50</td>
        <td>ICC755-1<br>DIS. PROY. ING.<br>LAB. COMP. 102</td>
        <td></td>
        <td>ICC752-1<br>PROY. DES SOFTW<br>LAB. COMP. 102</td>
        <td></td>
        <td></td>
        <td>EXT101-1<br>TALLER SABADO<br>AULA 1</td>
      </tr>
    </table>
    """.encode("latin-1")

    blocks = _service().parse_excel_schedule(html)

    assert len(blocks) == 3
    assert {b.block_weekday for b in blocks} == {1, 3, 6}

    wednesday = next(b for b in blocks if b.block_weekday == 3)
    assert wednesday.block_subject_code == "ICC752-1"
    assert wednesday.block_subject_name == "PROY. DES SOFTW"
    assert wednesday.block_start_time == time(10, 50)
    assert wednesday.block_end_time == time(11, 50)
