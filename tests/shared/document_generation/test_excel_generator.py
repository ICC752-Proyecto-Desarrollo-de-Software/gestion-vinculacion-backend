"""Pruebas unitarias para el generador transversal de libros Excel en tests/shared/document_generation/."""

import io
import zipfile
from datetime import date, datetime
from zoneinfo import ZoneInfo

import openpyxl

from app.shared.document_generation.excel_service import (
    TEMPLATES_DIR,
    ExcelGenerator,
    format_short_date,
)

SANTIAGO_TZ = ZoneInfo("America/Santiago")


def test_format_short_date() -> None:
    """Verifica el formato regional abreviado en español (ej. '21-sept')."""
    dt_sept = datetime(2026, 9, 21, 14, 30, tzinfo=SANTIAGO_TZ)
    assert format_short_date(dt_sept) == "21-sept"

    dt_oct = datetime(2026, 10, 5, 9, 0, tzinfo=SANTIAGO_TZ)
    assert format_short_date(dt_oct) == "5-oct"

    dt_naive = datetime(2026, 1, 15, 8, 0)
    assert format_short_date(dt_naive) == "15-ene"


def test_generate_tabular_sheet_with_native_dates() -> None:
    """Verifica la generación en memoria con fechas nativas de Excel formateadas como d-mmm."""
    headers = ["Fecha", "NOMBRE", "NUMERO DE MATRICULA", "Horas", "Total"]
    rows = [
        [date(2026, 9, 21), "Ana Rojas", "2021001", 3.5, 35000],
        [date(2026, 10, 5), "Carlos Pérez", "2021002", 4.0, 40000],
    ]

    buffer = ExcelGenerator.generate_tabular_sheet(
        headers, rows, sheet_title="Prueba Fechas Nativas"
    )
    assert isinstance(buffer, io.BytesIO)
    assert zipfile.is_zipfile(buffer)

    buffer.seek(0)
    wb = openpyxl.load_workbook(buffer)
    ws = wb.active

    # Validar cabeceras
    assert ws.title == "Prueba Fechas Nativas"
    assert ws.cell(row=1, column=1).value == "Fecha"

    # Validar fecha nativa de la fila 2
    cell_date = ws.cell(row=2, column=1)
    assert isinstance(cell_date.value, (date, datetime))
    assert cell_date.number_format == "d-mmm"
    assert cell_date.alignment.horizontal == "center"

    # Validar datos y montos
    assert ws.cell(row=2, column=2).value == "Ana Rojas"
    assert ws.cell(row=2, column=3).value == "2021001"
    assert ws.cell(row=2, column=5).number_format == "$#,##0"


def test_generate_from_template_with_plantilla_pagos() -> None:
    """Verifica la inyección sobre la plantilla base plantilla_pagos.xlsx con fechas nativas."""
    template_path = TEMPLATES_DIR / "plantilla_pagos.xlsx"
    assert template_path.exists(), "La plantilla base debe existir en templates/"

    rows = [
        [
            date(2026, 9, 21),
            "Estudiante Laborante",
            "2022001",
            "Taller Vocacional",
            3.0,
            10000.0,
            30000.0,
        ]
    ]

    buffer = ExcelGenerator.generate_from_template(
        template_path=template_path,
        rows=rows,
        start_row=2,
    )
    assert zipfile.is_zipfile(buffer)

    buffer.seek(0)
    wb = openpyxl.load_workbook(buffer)
    ws = wb.active

    # La cabecera original de la plantilla debe preservarse intacta
    assert ws.cell(row=1, column=1).value == "Fecha"
    assert ws.cell(row=1, column=2).value == "NOMBRE"
    assert ws.cell(row=1, column=3).value == "NUMERO DE MATRICULA"
    assert ws.cell(row=1, column=4).value == "Actividad"
    assert ws.cell(row=1, column=5).value == "Horas Trabajadas"
    assert ws.cell(row=1, column=6).value == "Valor Por hora"
    assert ws.cell(row=1, column=7).value == "Total"

    # Fila inyectada
    cell_date = ws.cell(row=2, column=1)
    assert isinstance(cell_date.value, (date, datetime))
    assert cell_date.number_format == "d-mmm"
    assert cell_date.alignment.horizontal == "center"

    assert ws.cell(row=2, column=2).value == "Estudiante Laborante"
    assert ws.cell(row=2, column=3).value == "2022001"
    assert ws.cell(row=2, column=4).value == "Taller Vocacional"
    assert ws.cell(row=2, column=5).value == 3.0
    assert ws.cell(row=2, column=6).value == 10000.0
    assert ws.cell(row=2, column=7).value == 30000.0


def test_generate_from_template_with_plantilla_sbl() -> None:
    """Verifica la inyección sobre la plantilla consolidada plantilla_sbl.xlsx."""
    template_path = TEMPLATES_DIR / "plantilla_sbl.xlsx"
    assert template_path.exists(), "La plantilla SBL debe existir en templates/"

    rows = [
        ["2021001", "APOYO VINCULACION TEMPRANA OCTUBRE 2026", 1234, 75000, 10],
        ["2021002", "APOYO VINCULACION TEMPRANA OCTUBRE 2026", 1234, 40000, 10],
    ]

    buffer = ExcelGenerator.generate_from_template(
        template_path=template_path,
        rows=rows,
        start_row=2,
    )
    assert zipfile.is_zipfile(buffer)

    buffer.seek(0)
    wb = openpyxl.load_workbook(buffer)
    ws = wb.active

    # La cabecera original de SBL debe preservarse
    assert ws.cell(row=1, column=1).value == "MATRICULA"
    assert ws.cell(row=1, column=2).value == "COMETIDO"
    assert ws.cell(row=1, column=3).value == "C.C"
    assert ws.cell(row=1, column=4).value == "MONTO"
    assert ws.cell(row=1, column=5).value == "Nº MES PAGO"

    # Fila inyectada 2
    assert ws.cell(row=2, column=1).value == "2021001"
    assert ws.cell(row=2, column=2).value == "APOYO VINCULACION TEMPRANA OCTUBRE 2026"
    assert ws.cell(row=2, column=3).value == 1234
    assert ws.cell(row=2, column=4).value == 75000
    assert ws.cell(row=2, column=5).value == 10

    # Fila inyectada 3
    assert ws.cell(row=3, column=1).value == "2021002"
    assert ws.cell(row=3, column=4).value == 40000
