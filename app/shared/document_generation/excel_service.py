"""Servicio transversal para la generación en memoria de libros Excel (.xlsx).

Provee utilidades de formateo regional y construcción estructurada de planillas
sin persistir archivos temporales en disco.
"""

import io
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

SANTIAGO_TZ = ZoneInfo("America/Santiago")

SHORT_MONTHS = [
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sept",
    "oct",
    "nov",
    "dic",
]

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def format_short_date(dt: datetime) -> str:
    """Formatea un datetime en formato regional abreviado 'd-mes' (ej. '21-sept').

    Args:
        dt (datetime): Fecha y hora a formatear. Si no tiene tzinfo, se asume Santiago.

    Returns:
        str: Cadena formateada en minúsculas en español (ej. '21-sept', '5-oct').
    """
    if dt.tzinfo is None:
        local_dt = dt.replace(tzinfo=SANTIAGO_TZ)
    else:
        local_dt = dt.astimezone(SANTIAGO_TZ)

    month_str = SHORT_MONTHS[local_dt.month - 1]
    return f"{local_dt.day}-{month_str}"


class ExcelGenerator:
    """Generador en memoria de planillas Excel utilizando openpyxl."""

    _HEADER_FILL = PatternFill(
        start_color="1F4E78",
        end_color="1F4E78",
        fill_type="solid",
    )
    _HEADER_FONT = Font(
        name="Calibri",
        size=11,
        bold=True,
        color="FFFFFF",
    )
    _DATA_FONT = Font(
        name="Calibri",
        size=10,
    )
    _THIN_SIDE = Side(border_style="thin", color="D9D9D9")
    _CELL_BORDER = Border(
        left=_THIN_SIDE,
        right=_THIN_SIDE,
        top=_THIN_SIDE,
        bottom=_THIN_SIDE,
    )

    @classmethod
    def generate_tabular_sheet(
        cls,
        headers: Sequence[str],
        rows: Sequence[Sequence[Any]],
        sheet_title: str = "Planilla",
    ) -> io.BytesIO:
        """Construye un libro Excel estructurado en memoria a partir de cabeceras y filas.

        Args:
            headers (Sequence[str]): Nombres de las columnas de la cabecera.
            rows (Sequence[Sequence[Any]]): Lista de tuplas o listas con los valores de cada fila.
            sheet_title (str, optional): Nombre de la pestaña de la hoja. Defaults to "Planilla".

        Returns:
            io.BytesIO: Buffer binario en memoria posicionado al inicio.
        """
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_title

        # Escribir cabecera
        ws.append(list(headers))
        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_num)
            cell.fill = cls._HEADER_FILL
            cell.font = cls._HEADER_FONT
            cell.alignment = Alignment(
                horizontal="center", vertical="center", wrap_text=True
            )
            cell.border = cls._CELL_BORDER

        # Escribir datos
        for row_idx, row_data in enumerate(rows, start=2):
            ws.append(list(row_data))
            for col_idx in range(1, len(row_data) + 1):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.font = cls._DATA_FONT
                cell.border = cls._CELL_BORDER

                # Formateo numérico y alineación semántica
                val = cell.value
                if isinstance(val, (date, datetime)):
                    cell.number_format = "d-mmm"
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                elif isinstance(val, (int, float)):
                    if isinstance(val, int) and val >= 1000:
                        cell.number_format = "$#,##0"
                    elif isinstance(val, float):
                        cell.number_format = "#,##0.00"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center")

        # Ajuste dinámico de ancho de columnas
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val_str = str(cell.value or "")
                max_len = max(max_len, len(val_str))
            ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer

    @classmethod
    def generate_from_template(
        cls,
        template_path: str | Path,
        rows: Sequence[Sequence[Any]],
        start_row: int = 2,
    ) -> io.BytesIO:
        """Carga una plantilla Excel preexistente y rellena filas a partir de una fila base.

        Args:
            template_path (str | Path): Ruta al archivo de plantilla .xlsx.
            rows (Sequence[Sequence[Any]]): Filas de datos a insertar.
            start_row (int, optional): Índice de fila donde comenzar a escribir datos. Defaults to 2.

        Returns:
            io.BytesIO: Buffer binario en memoria con el archivo generado.
        """
        path = Path(template_path)
        if not path.is_absolute():
            path = TEMPLATES_DIR / path

        wb = openpyxl.load_workbook(path)
        ws = wb.active

        current_row = start_row
        for row_data in rows:
            for col_idx, val in enumerate(row_data, start=1):
                cell = ws.cell(row=current_row, column=col_idx, value=val)
                cell.font = cls._DATA_FONT
                cell.border = cls._CELL_BORDER

                if isinstance(val, (date, datetime)):
                    cell.number_format = "d-mmm"
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                elif isinstance(val, (int, float)):
                    if col_idx in (6, 7):
                        cell.number_format = "$#,##0"
                        cell.alignment = Alignment(
                            horizontal="right", vertical="center"
                        )
                    elif col_idx == 5:
                        cell.number_format = "#,##0.0"
                        cell.alignment = Alignment(
                            horizontal="center", vertical="center"
                        )
                    else:
                        cell.alignment = Alignment(
                            horizontal="right", vertical="center"
                        )
                elif col_idx in (1, 3):
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center")
            current_row += 1

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        return buffer
