"""Servicio de negocio para la gestión de disponibilidad horaria y parseo de horarios."""

import io
import re
from datetime import time
from html.parser import HTMLParser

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
    PeriodInfo,
    ScheduleCommentUpdate,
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

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.current_row: list[str] = []
        self.current_cell: list[str] = []
        self.in_cell = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if tag_lower in ("td", "th"):
            self.in_cell = True
            self.current_cell = []
        elif tag_lower in ("br", "p", "tr") and self.in_cell:
            self.current_cell.append("\n")
        elif tag_lower == "tr":
            self.current_row = []

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if tag_lower in ("td", "th"):
            self.in_cell = False
            cell_text = "".join(self.current_cell).strip()
            self.current_row.append(cell_text)
        elif tag_lower == "tr" and self.current_row:
            self.rows.append(self.current_row)

    def handle_data(self, data: str) -> None:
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
        except UnicodeDecodeError:
            pass

        # 1. Detectar si es exportación de tabla HTML (Intranet UFRO suele guardar HTML con extensión .xls)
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
        except (ValueError, TypeError, KeyError, ImportError) as err:
            logger.debug(f"No se pudo parsear como .xlsx con openpyxl: {err}")

        # 3. Probar xlrd (.xls binario legacy) si la librería estuviera presente
        try:
            import xlrd

            book = xlrd.open_workbook(file_contents=file_bytes)
            sheet = book.sheet_by_index(0)
            for r in range(sheet.nrows):
                row_vals = [str(sheet.cell_value(r, c)).strip() for c in range(sheet.ncols)]
                rows.append(row_vals)
            if rows:
                return rows
        except (ImportError, ValueError, RuntimeError) as err:
            logger.debug(f"No se pudo parsear con xlrd: {err}")

        return rows

    def parse_excel_schedule(self, file_bytes: bytes) -> list[ClassBlockCreate]:
        """Procesa los bytes de la planilla y extrae los bloques de clase ocupados."""
        rows = self._extract_rows_from_bytes(file_bytes)
        if not rows:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El archivo proporcionado no contiene datos de horario válidos.",
            )

        # Buscar encabezados de días para detectar grilla de Intranet UFRO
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
                            logger.warning(f"Error al instanciar bloque de clase: {err}")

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
                logger.warning(f"Error parseando fila de tabla plana: {err}")
                continue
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

    async def update_schedule_comment(
        self,
        user: FirebaseUserSchema,
        year: int,
        semester: int,
        payload: ScheduleCommentUpdate,
    ) -> AcademicScheduleResponse:
        """Actualiza o asigna la nota/comentario del horario para un periodo."""
        staff = await self._get_staff_or_raise(user.email)
        schedule = await schedule_repository.update_schedule_comments(
            self.session, staff.id_staff, year, semester, payload.schedule_comments
        )
        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe un horario registrado para el periodo {year}-{semester} sobre el cual asignar comentarios.",
            )
        return AcademicScheduleResponse.model_validate(schedule)

    async def delete_schedule_comment(
        self, user: FirebaseUserSchema, year: int, semester: int
    ) -> AcademicScheduleResponse:
        """Elimina el comentario/nota asignado al horario del periodo especificado."""
        staff = await self._get_staff_or_raise(user.email)
        schedule = await schedule_repository.update_schedule_comments(
            self.session, staff.id_staff, year, semester, None
        )
        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe un horario registrado para el periodo {year}-{semester}.",
            )
        return AcademicScheduleResponse.model_validate(schedule)

    async def get_schedule_by_staff_id(
        self, staff_id: int, year: int, semester: int
    ) -> AcademicScheduleResponse:
        """Endpoint para la coordinación: obtiene el horario completo de cualquier laborante."""
        schedule = await schedule_repository.get_schedule_by_staff_and_period(
            self.session, staff_id, year, semester
        )
        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"El laborante ID {staff_id} no posee un horario registrado para el periodo {year}-{semester}.",
            )
        return AcademicScheduleResponse.model_validate(schedule)

    async def check_staff_availability(
        self, payload: AvailabilityCheckRequest
    ) -> AvailabilityCheckResponse:
        """Verifica la disponibilidad masiva de laborantes para una actividad especificada."""
        # 1. Determinar año y semestre a partir de start_datetime si no vienen dados
        year = payload.year or payload.start_datetime.year
        semester = payload.semester or (1 if payload.start_datetime.month <= 6 else 2)

        # ISO weekday: 1=Lunes ... 7=Domingo
        weekday = payload.start_datetime.isoweekday()
        start_t = payload.start_datetime.time()
        end_t = payload.end_datetime.time()

        # 2. Buscar candidatos en la BD según los filtros
        target_staff, missing_ids = await schedule_repository.get_staff_candidates(
            self.session,
            staff_ids=payload.staff_ids,
            degree_id=payload.degree_id,
            faculty_id=payload.faculty_id,
        )

        results: list[StaffAvailabilityResult] = []

        # 3. Evaluar solapamientos para cada laborante
        for staff in target_staff:
            user = staff.user
            schedule = await schedule_repository.get_schedule_by_staff_and_period(
                self.session, staff.id_staff, year, semester
            )

            overlapping_blocks: list[OverlappingBlockInfo] = []

            if schedule and schedule.class_blocks:
                for block in schedule.class_blocks:
                    if (
                        block.block_weekday == weekday
                        and block.block_start_time < end_t
                        and block.block_end_time > start_t
                    ):
                        overlapping_blocks.append(
                            OverlappingBlockInfo(
                                block_subject_name=block.block_subject_name,
                                block_subject_code=block.block_subject_code,
                                block_weekday=block.block_weekday,
                                block_start_time=block.block_start_time,
                                block_end_time=block.block_end_time,
                            )
                        )

            is_busy = len(overlapping_blocks) > 0

            results.append(
                StaffAvailabilityResult(
                    staff_id=staff.id_staff,
                    user_name=user.user_name if user else "",
                    user_lastname=user.user_lastname if user else "",
                    user_email=user.user_email if user else "",
                    busy=is_busy,
                    overlapping_blocks=overlapping_blocks,
                )
            )

        return AvailabilityCheckResponse(
            checked_period=PeriodInfo(year=year, semester=semester),
            results=results,
            missing_staff_ids=missing_ids,
        )
