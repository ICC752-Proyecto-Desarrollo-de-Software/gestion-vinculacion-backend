"""Servicio de negocio para la gestión de disponibilidad horaria y parseo de horarios."""

from datetime import time
from html.parser import HTMLParser
import io
import re
from fastapi import HTTPException, UploadFile, status
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.student_staff.repositories import schedule_repository
from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    AvailabilityCheckRequest,
    AvailabilityCheckResponse,
    ClassBlockCreate,
    OverlappingBlockInfo,
    StaffAvailabilityResult,
)

WEEKDAY_MAP = {
    "LUNES": 1,
    "MARTES": 2,
    "MIÉRCOLES": 3,
    "MIERCOLES": 3,
    "JUEVES": 4,
    "VIERNES": 5,
    "SÁBADO": 6,
    "SABADO": 6,
    "DOMINGO": 7,
}

TIME_PATTERN = re.compile(r"(\d{1,2})[:.](\d{2})")


class UFROHTMLTableParser(HTMLParser):
    """Parser liviano para leer tablas HTML (exportaciones típicas de Intranet en formato .xls)."""

    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self.current_row: list[str] = []
        self.current_cell: list[str] = []
        self.in_cell = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        tag_lower = tag.lower()
        if tag_lower in ("td", "th"):
            self.in_cell = True
            self.current_cell = []
        elif tag_lower in ("br", "p", "tr") and self.in_cell:
            self.current_cell.append("\n")
        elif tag_lower == "tr":
            self.current_row = []

    def handle_endtag(self, tag: str):
        tag_lower = tag.lower()
        if tag_lower in ("td", "th"):
            self.in_cell = False
            cell_text = "".join(self.current_cell).strip()
            self.current_row.append(cell_text)
        elif tag_lower == "tr":
            if self.current_row:
                self.rows.append(self.current_row)

    def handle_data(self, data: str):
        if self.in_cell:
            self.current_cell.append(data)


class ScheduleService:
    """Servicio para procesar horarios académicos y consultar disponibilidad."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _get_staff_or_raise(self, email: str):
        """Valida que el usuario tenga un perfil de laborante registrado."""
        staff = await schedule_repository.get_student_staff_by_email(self.session, email)
        if not staff:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El usuario autenticado no posee un perfil de laborante activo.",
            )
        return staff

    def _extract_rows_from_bytes(self, file_bytes: bytes) -> list[list[str]]:
        """Extrae filas como matriz de texto desde .xlsx, .xls o exportaciones HTML de Intranet."""
        rows: list[list[str]] = []
        content_str = ""
        try:
            content_str = file_bytes.decode("utf-8", errors="ignore")
        except (UnicodeDecodeError, ValueError) as err:
            logger.warning(f"No se pudo decodificar el archivo como texto UTF-8: {err}")

        # 1. Detectar si es exportación de tabla HTML
        if "<table" in content_str.lower() or "<tr" in content_str.lower():
            parser = UFROHTMLTableParser()
            parser.feed(content_str)
            if parser.rows:
                return parser.rows

        # 2. Probar openpyxl (.xlsx)
        try:
            from openpyxl import load_workbook
            wb = load_workbook(filename=io.BytesIO(file_bytes), data_only=True)
            sheet = wb.active
            if sheet:
                for r in sheet.iter_rows(values_only=True):
                    rows.append([str(c).strip() if c is not None else "" for c in r])
                if rows:
                    return rows
        except (ImportError, ValueError, KeyError) as err:
            logger.info(f"Openpyxl no pudo procesar el archivo: {err}")

        # 3. Probar xlrd (.xls binario legacy) si la librería está instalada
        try:
            import xlrd
            book = xlrd.open_workbook(file_contents=file_bytes)
            sheet = book.sheet_by_index(0)
            for r in range(sheet.nrows):
                row_vals = [str(sheet.cell_value(r, c)).strip() for c in range(sheet.ncols)]
                rows.append(row_vals)
            if rows:
                return rows
        except (ImportError, ValueError, KeyError) as err:
            logger.info(f"Xlrd no estuvo disponible o falló: {err}")

        return rows

    def parse_excel_schedule(self, file_bytes: bytes) -> list[ClassBlockCreate]:
        """Procesa los bytes de la planilla y extrae los bloques de clase ocupados."""
        rows = self._extract_rows_from_bytes(file_bytes)
        if not rows:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El archivo proporcionado no contiene datos de horario válidos.",
            )

        header_row_idx = -1
        day_col_map: dict[int, int] = {}

        for idx, row in enumerate(rows):
            row_str = [str(cell).upper().strip() if cell is not None else "" for cell in row]
            matched_days = {}
            for col_idx, cell_val in enumerate(row_str):
                for day_name, day_num in WEEKDAY_MAP.items():
                    if day_name in cell_val:
                        matched_days[col_idx] = day_num
                        break
            if len(matched_days) >= 3:
                header_row_idx = idx
                day_col_map = matched_days
                break

        if header_row_idx != -1 and day_col_map:
            blocks = self._parse_ufro_intranet_grid(rows, header_row_idx, day_col_map)
        else:
            blocks = self._parse_flat_table(rows)

        if not blocks:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se encontraron bloques de clase ocupados en el horario de la Intranet.",
            )

        return blocks

    def _parse_ufro_intranet_grid(
        self, rows: list[list[str]], header_idx: int, day_col_map: dict[int, int]
    ) -> list[ClassBlockCreate]:
        """Parsea la matriz visual semanal de la Intranet UFRO."""
        blocks: list[ClassBlockCreate] = []
        i = header_idx + 1
        num_rows = len(rows)

        while i < num_rows:
            row = rows[i]
            if not row or not any(row):
                i += 1
                continue

            col0_cell = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
            col1_cell = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""

            start_t: time | None = None
            end_t: time | None = None
            rows_in_block = 1

            found_times = TIME_PATTERN.findall(col0_cell + " " + col1_cell)

            if len(found_times) >= 2:
                start_t = time(int(found_times[0][0]), int(found_times[0][1]))
                end_t = time(int(found_times[1][0]), int(found_times[1][1]))
                rows_in_block = 1
            elif len(found_times) == 1:
                start_t = time(int(found_times[0][0]), int(found_times[0][1]))
                if i + 1 < num_rows:
                    next_row = rows[i + 1]
                    next_c0 = str(next_row[0]).strip() if len(next_row) > 0 and next_row[0] is not None else ""
                    next_c1 = str(next_row[1]).strip() if len(next_row) > 1 and next_row[1] is not None else ""
                    next_times = TIME_PATTERN.findall(next_c0 + " " + next_c1)
                    if len(next_times) >= 1:
                        end_t = time(int(next_times[0][0]), int(next_times[0][1]))
                        rows_in_block = 2
            else:
                if i + 2 < num_rows:
                    r1 = rows[i + 1]
                    r2 = rows[i + 2]
                    c1 = (str(r1[0]) if len(r1) > 0 else "") + " " + (str(r1[1]) if len(r1) > 1 else "")
                    c2 = (str(r2[0]) if len(r2) > 0 else "") + " " + (str(r2[1]) if len(r2) > 1 else "")
                    t1 = TIME_PATTERN.findall(c1)
                    t2 = TIME_PATTERN.findall(c2)
                    if t1 and t2:
                        start_t = time(int(t1[0][0]), int(t1[0][1]))
                        end_t = time(int(t2[0][0]), int(t2[0][1]))
                        rows_in_block = 3

            if not start_t or not end_t:
                i += 1
                continue

            for col_idx, weekday in day_col_map.items():
                content_pieces: list[str] = []
                for r_offset in range(rows_in_block):
                    curr_r = rows[i + r_offset]
                    if col_idx < len(curr_r) and curr_r[col_idx] is not None:
                        val = str(curr_r[col_idx]).strip()
                        if val and val.lower() != "none":
                            content_pieces.append(val)

                if content_pieces:
                    full_text = "\n".join(content_pieces).strip()
                    if full_text:
                        lines = [line.strip() for line in full_text.split("\n") if line.strip()]
                        code = lines[0] if len(lines) > 0 else "Ocupado"
                        name = lines[1] if len(lines) > 1 else code

                        try:
                            blocks.append(
                                ClassBlockCreate(
                                    block_subject_name=name,
                                    block_subject_code=code,
                                    block_weekday=weekday,
                                    block_start_time=start_t,
                                    block_end_time=end_t,
                                )
                            )
                        except (ValueError, TypeError) as err:
                            logger.debug(f"Descartando bloque no válido: {err}")

            i += rows_in_block

        return blocks

    def _parse_flat_table(self, rows: list[list[str]]) -> list[ClassBlockCreate]:
        """Parsea una tabla plana de 5 columnas."""
        blocks: list[ClassBlockCreate] = []
        for row in rows[1:]:
            if not row or not any(row):
                continue
            try:
                subject_name = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
                subject_code = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
                weekday = int(row[2]) if len(row) > 2 else 1

                start_raw = str(row[3]).strip() if len(row) > 3 else "08:00"
                end_raw = str(row[4]).strip() if len(row) > 4 else "09:00"

                t1 = TIME_PATTERN.findall(start_raw)
                t2 = TIME_PATTERN.findall(end_raw)

                start_t = time(int(t1[0][0]), int(t1[0][1])) if t1 else time(8, 0)
                end_t = time(int(t2[0][0]), int(t2[0][1])) if t2 else time(9, 0)

                blocks.append(
                    ClassBlockCreate(
                        block_subject_name=subject_name,
                        block_subject_code=subject_code,
                        block_weekday=weekday,
                        block_start_time=start_t,
                        block_end_time=end_t,
                    )
                )
            except (ValueError, TypeError, IndexError) as err:
                logger.debug(f"Descartando fila de tabla plana no válida: {err}")
        return blocks

    async def get_my_schedule(
        self, user: FirebaseUserSchema, year: int, semester: int
    ) -> AcademicScheduleResponse:
        """Obtiene el horario y bloques registrados para el laborante autenticado."""
        staff = await self._get_staff_or_raise(user.email)
        schedule = await schedule_repository.get_schedule_by_staff_and_period(
            self.session, staff.id_staff, year, semester
        )

        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe un horario registrado para el periodo {year}-{semester}.",
            )

        return AcademicScheduleResponse.model_validate(schedule)

    async def upload_schedule_excel(
        self,
        user: FirebaseUserSchema,
        file: UploadFile,
        year: int,
        semester: int,
        comments: str | None = None,
    ) -> AcademicScheduleResponse:
        """Recibe la planilla Excel o HTML (.xls / .xlsx), la procesa y guarda los bloques."""
        if not file.filename or not (
            file.filename.lower().endswith(".xlsx") or file.filename.lower().endswith(".xls")
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Formato de archivo no soportado. Debe subir un archivo .xlsx o .xls",
            )

        staff = await self._get_staff_or_raise(user.email)
        contents = await file.read()
        blocks = self.parse_excel_schedule(contents)

        updated_schedule = await schedule_repository.save_or_replace_schedule(
            self.session, staff.id_staff, year, semester, blocks, comments
        )
        return AcademicScheduleResponse.model_validate(updated_schedule)

    async def update_my_schedule(
        self,
        user: FirebaseUserSchema,
        year: int,
        semester: int,
        blocks_data: list[ClassBlockCreate],
        comments: str | None = None,
    ) -> AcademicScheduleResponse:
        """Actualiza manualmente la lista de bloques ocupados para un periodo."""
        staff = await self._get_staff_or_raise(user.email)
        updated_schedule = await schedule_repository.save_or_replace_schedule(
            self.session, staff.id_staff, year, semester, blocks_data, comments
        )
        return AcademicScheduleResponse.model_validate(updated_schedule)

    async def update_my_comment(
        self,
        user: FirebaseUserSchema,
        year: int,
        semester: int,
        comments: str,
    ) -> AcademicScheduleResponse:
        """Actualiza o agrega exclusivamente el comentario del horario."""
        staff = await self._get_staff_or_raise(user.email)
        updated = await schedule_repository.update_schedule_comments(
            self.session, staff.id_staff, year, semester, comments
        )
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe un horario registrado para el periodo {year}-{semester}.",
            )
        return AcademicScheduleResponse.model_validate(updated)

    async def delete_my_comment(
        self,
        user: FirebaseUserSchema,
        year: int,
        semester: int,
    ) -> AcademicScheduleResponse:
        """Elimina el comentario asociado al horario asignándolo como nulo."""
        staff = await self._get_staff_or_raise(user.email)
        updated = await schedule_repository.update_schedule_comments(
            self.session, staff.id_staff, year, semester, None
        )
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe un horario registrado para el periodo {year}-{semester}.",
            )
        return AcademicScheduleResponse.model_validate(updated)

    async def get_staff_schedule_by_id(
        self, staff_id: int, year: int, semester: int
    ) -> AcademicScheduleResponse:
        """Permite a la coordinación obtener el horario completo de un laborante específico."""
        staff = await schedule_repository.get_staff_by_id(self.session, staff_id)
        if not staff:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No se encontró el laborante con ID {staff_id}.",
            )

        schedule = await schedule_repository.get_schedule_by_staff_and_period(
            self.session, staff_id, year, semester
        )

        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"El laborante no tiene un horario registrado para el periodo {year}-{semester}.",
            )

        return AcademicScheduleResponse.model_validate(schedule)

    async def check_staff_availability(
        self, payload: AvailabilityCheckRequest
    ) -> AvailabilityCheckResponse:
        """Consulta en lote si los laborantes seleccionados tienen clases ocupadas en un rango de fecha/hora."""
        start_dt = payload.start_datetime
        end_dt = payload.end_datetime

        eval_year = payload.year if payload.year else start_dt.year
        eval_semester = payload.semester if payload.semester else (1 if start_dt.month <= 7 else 2)
        weekday_iso = start_dt.isoweekday()

        staff_members = await schedule_repository.get_staff_members_for_check(
            self.session,
            staff_ids=payload.staff_ids,
            degree_id=payload.degree_id,
            faculty_id=payload.faculty_id,
        )

        found_staff_ids = {s.id_staff for s in staff_members}
        missing_ids: list[int] = []
        if payload.staff_ids:
            missing_ids = [sid for sid in payload.staff_ids if sid not in found_staff_ids]

        results: list[StaffAvailabilityResult] = []

        for staff in staff_members:
            user_obj = staff.user
            staff_name = f"{user_obj.user_name} {user_obj.user_lastname}".strip() if user_obj else f"Laborante {staff.id_staff}"
            staff_email = user_obj.user_email if user_obj else ""

            overlapping = await schedule_repository.get_overlapping_blocks(
                self.session,
                staff_id=staff.id_staff,
                year=eval_year,
                semester=eval_semester,
                weekday=weekday_iso,
                check_start=start_dt.time(),
                check_end=end_dt.time(),
            )

            is_busy = len(overlapping) > 0
            overlap_infos = [
                OverlappingBlockInfo(
                    subject_code=b.block_subject_code,
                    subject_name=b.block_subject_name,
                    block_start_time=b.block_start_time,
                    block_end_time=b.block_end_time,
                )
                for b in overlapping
            ]

            results.append(
                StaffAvailabilityResult(
                    id_staff=staff.id_staff,
                    staff_name=staff_name,
                    staff_email=staff_email,
                    busy=is_busy,
                    overlapping_blocks=overlap_infos,
                )
            )

        return AvailabilityCheckResponse(
            check_date=start_dt.date(),
            start_time=start_dt.time(),
            end_time=end_dt.time(),
            year=eval_year,
            semester=eval_semester,
            results=results,
            missing_staff_ids=missing_ids,
        )
