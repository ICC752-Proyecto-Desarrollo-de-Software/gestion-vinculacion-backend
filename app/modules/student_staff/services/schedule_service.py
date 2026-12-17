import io
import re
import unicodedata
import zipfile
from datetime import time
from html.parser import HTMLParser
from typing import Final

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.student_staff.models.academic_schedule_model import AcademicSchedule
from app.modules.student_staff.repositories import schedule_repository
from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    AvailabilityCheckRequest,
    AvailabilityCheckResponse,
    AvailabilityRangeItem,
    AvailabilityRangesCheckRequest,
    AvailabilityRangesCheckResponse,
    ClassBlockCreate,
    OverlappingBlockInfo,
    StaffAvailabilityResult,
)
from app.modules.student_staff.services.availability import (
    find_overlapping_blocks,
    iter_day_intervals,
)
from app.shared.time_utils import ensure_santiago, resolve_academic_period

WEEKDAY_MAP: Final[dict[str, int]] = {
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

MAX_SCHEDULE_FILE_SIZE = 5 * 1024 * 1024
OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _normalize_text(text: str) -> str:
    """Elimina tildes/diacríticos y convierte a mayúsculas para comparación segura."""
    normalized = unicodedata.normalize("NFKD", text)
    without_accents = "".join(c for c in normalized if not unicodedata.combining(c))
    return without_accents.strip().upper()


def _resolve_ranges_periods(
    payload: AvailabilityRangesCheckRequest,
) -> dict[str, tuple[int, int]]:
    """Deriva el periodo académico de cada rango, aplicando los overrides del payload."""
    periods: dict[str, tuple[int, int]] = {}
    for item in payload.ranges:
        year, semester = resolve_academic_period(item.start_datetime)
        periods[item.range_id] = (
            payload.year if payload.year is not None else year,
            payload.semester if payload.semester is not None else semester,
        )
    return periods


class UFROHTMLTableParser(HTMLParser):
    """Parser liviano para leer tablas HTML (exportaciones típicas de Intranet en formato .xls)."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.current_row: list[str] = []
        self.current_cell: list[str] = []
        self.in_cell: bool = False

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
        staff = await schedule_repository.get_student_staff_by_email(
            self.session, email
        )
        if not staff:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El usuario autenticado no posee un perfil de laborante activo.",
            )
        return staff

    async def _commit_and_reload(
        self,
        schedule: AcademicSchedule,
        staff_id: int,
        year: int,
        semester: int,
    ) -> AcademicScheduleResponse:
        """Confirma la transacción y recarga el horario con sus bloques actualizados."""
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "No se pudo guardar el horario: los bloques incumplen una "
                    "restricción de integridad."
                ),
            ) from exc

        self.session.expire(schedule)

        persisted = await schedule_repository.get_schedule_by_staff_and_period(
            self.session, staff_id, year, semester
        )
        if not persisted:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="No fue posible recargar el horario recién guardado.",
            )
        return AcademicScheduleResponse.model_validate(persisted)

    def _extract_rows_from_bytes(self, file_bytes: bytes) -> list[list[str]]:
        """Extrae filas como matriz de texto desde .xlsx o exportaciones HTML de Intranet.

        Los archivos .xls binarios antiguos (formato OLE) no están soportados; se
        responde con un 400 claro para que el usuario los convierta a .xlsx.
        """
        if file_bytes.startswith(b"PK\x03\x04"):
            try:
                from openpyxl import load_workbook

                wb = load_workbook(filename=io.BytesIO(file_bytes), data_only=True)
                sheet = wb.active
                if sheet:
                    rows = [
                        [str(c).strip() if c is not None else "" for c in r]
                        for r in sheet.iter_rows(values_only=True)
                    ]
                    if rows:
                        return rows
            except zipfile.BadZipFile, OSError, KeyError, ValueError:
                pass

        if file_bytes.startswith(OLE_SIGNATURE):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Los archivos .xls binarios no están soportados. "
                    "Convierta el horario a .xlsx o expórtelo como HTML."
                ),
            )

        for encoding in ("utf-8", "latin-1"):
            try:
                content_str = file_bytes.decode(encoding)
            except UnicodeDecodeError:
                continue

            if "<table" in content_str.lower() or "<tr" in content_str.lower():
                parser = UFROHTMLTableParser()
                parser.feed(content_str)
                if parser.rows:
                    return parser.rows

        return []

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
            row_str = [
                _normalize_text(str(cell)) if cell is not None else "" for cell in row
            ]
            matched_days = {}
            for col_idx, cell_val in enumerate(row_str):
                for day_name, day_num in WEEKDAY_MAP.items():
                    if _normalize_text(day_name) in cell_val:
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
                detail="No se encontraron bloques de clase ocupados en la planilla subida.",
            )

        return blocks

    def _parse_ufro_intranet_grid(
        self,
        rows: list[list[str]],
        header_idx: int,
        day_col_map: dict[int, int],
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

            col0_cell = (
                str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
            )
            col1_cell = (
                str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
            )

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
                    next_c0 = (
                        str(next_row[0]).strip()
                        if len(next_row) > 0 and next_row[0] is not None
                        else ""
                    )
                    next_c1 = (
                        str(next_row[1]).strip()
                        if len(next_row) > 1 and next_row[1] is not None
                        else ""
                    )
                    next_times = TIME_PATTERN.findall(next_c0 + " " + next_c1)
                    if len(next_times) >= 1:
                        end_t = time(int(next_times[0][0]), int(next_times[0][1]))
                        rows_in_block = 2
            else:
                if i + 2 < num_rows:
                    r1 = rows[i + 1]
                    r2 = rows[i + 2]
                    c1 = (
                        (str(r1[0]) if len(r1) > 0 else "")
                        + " "
                        + (str(r1[1]) if len(r1) > 1 else "")
                    )
                    c2 = (
                        (str(r2[0]) if len(r2) > 0 else "")
                        + " "
                        + (str(r2[1]) if len(r2) > 1 else "")
                    )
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
                        lines = [
                            line.strip()
                            for line in full_text.split("\n")
                            if line.strip()
                        ]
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
                        except ValueError, TypeError:
                            pass

            i += rows_in_block

        return blocks

    def _parse_flat_table(self, rows: list[list[str]]) -> list[ClassBlockCreate]:
        """Parsea una tabla plana de 5 columnas (Asignatura, Código, Día, Inicio, Fin)."""
        blocks: list[ClassBlockCreate] = []
        for row in rows[1:]:
            if not row or not any(row):
                continue
            try:
                subject_name = (
                    str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
                )
                subject_code = (
                    str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
                )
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
            except ValueError, TypeError, IndexError:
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
        """Recibe el Excel/HTML (.xls/.xlsx), lo procesa y guarda los bloques en BD."""
        if not file.filename or not (
            file.filename.lower().endswith(".xlsx")
            or file.filename.lower().endswith(".xls")
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Formato de archivo no soportado. Debe subir un archivo .xlsx o .xls",
            )

        staff = await self._get_staff_or_raise(user.email)
        contents = bytearray()
        while chunk := await file.read(1024 * 1024):
            if len(contents) + len(chunk) > MAX_SCHEDULE_FILE_SIZE:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El archivo supera el tamaño máximo permitido de 5 MB.",
                )
            contents.extend(chunk)

        blocks = self.parse_excel_schedule(bytes(contents))

        updated_schedule = await schedule_repository.save_or_replace_schedule(
            self.session, staff.id_staff, year, semester, blocks, comments
        )
        return await self._commit_and_reload(
            updated_schedule, staff.id_staff, year, semester
        )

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
            self.session,
            staff.id_staff,
            year,
            semester,
            blocks_data,
            comments,
        )
        return await self._commit_and_reload(
            updated_schedule, staff.id_staff, year, semester
        )

    async def update_schedule_comments_only(
        self,
        user: FirebaseUserSchema,
        year: int,
        semester: int,
        comments: str | None,
    ) -> AcademicScheduleResponse:
        """Actualiza únicamente las notas/comentarios del horario."""
        staff = await self._get_staff_or_raise(user.email)
        updated_schedule = await schedule_repository.update_schedule_comments_only(
            self.session, staff.id_staff, year, semester, comments
        )
        if not updated_schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe un horario registrado para el periodo {year}-{semester}.",
            )
        return await self._commit_and_reload(
            updated_schedule, staff.id_staff, year, semester
        )

    async def delete_schedule_comments(
        self, user: FirebaseUserSchema, year: int, semester: int
    ) -> AcademicScheduleResponse:
        """Elimina el comentario del horario del laborante (lo deja en null)."""
        return await self.update_schedule_comments_only(user, year, semester, None)

    async def get_schedule_by_staff_id(
        self, staff_id: int, year: int, semester: int
    ) -> AcademicScheduleResponse:
        """Consulta el horario de un laborante específico por su ID."""
        schedule = await schedule_repository.get_schedule_by_staff_and_period(
            self.session, staff_id, year, semester
        )
        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe horario registrado para el laborante {staff_id} en el periodo {year}-{semester}.",
            )
        return AcademicScheduleResponse.model_validate(schedule)

    async def check_batch_availability(
        self, payload: AvailabilityCheckRequest
    ) -> AvailabilityCheckResponse:
        """Realiza la verificación masiva de traslapes de horario para laborantes."""
        start_datetime = ensure_santiago(payload.start_datetime)
        end_datetime = ensure_santiago(payload.end_datetime)

        default_year, default_semester = resolve_academic_period(start_datetime)
        req_year = payload.year or default_year
        req_semester = payload.semester or default_semester

        intervals = list(iter_day_intervals(start_datetime, end_datetime))

        (
            staff_members,
            missing_ids,
        ) = await schedule_repository.get_staff_members_by_filters(
            self.session,
            staff_ids=payload.staff_ids,
            degree_ids=payload.degree_ids,
            faculty_ids=payload.faculty_ids,
        )

        schedules_by_staff = (
            await schedule_repository.get_schedules_by_staff_ids_and_period(
                self.session,
                [staff.id_staff for staff in staff_members],
                req_year,
                req_semester,
            )
        )

        results: list[StaffAvailabilityResult] = []

        for staff in staff_members:
            schedule = schedules_by_staff.get(staff.id_staff)
            blocks = schedule.class_blocks if schedule else []
            overlapping_blocks = find_overlapping_blocks(blocks, intervals)

            staff_name = None
            staff_email = None
            if staff.user:
                staff_name = (
                    f"{staff.user.user_name} {staff.user.user_lastname}".strip()
                )
                staff_email = staff.user.user_email

            results.append(
                StaffAvailabilityResult(
                    id_staff=staff.id_staff,
                    staff_name=staff_name,
                    staff_email=staff_email,
                    has_schedule=schedule is not None,
                    is_busy=bool(overlapping_blocks),
                    overlapping_blocks=[
                        OverlappingBlockInfo(
                            block_subject_name=block.block_subject_name,
                            block_subject_code=block.block_subject_code,
                            block_weekday=block.block_weekday,
                            block_start_time=block.block_start_time,
                            block_end_time=block.block_end_time,
                        )
                        for block in overlapping_blocks
                    ],
                )
            )

        return AvailabilityCheckResponse(
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            year=req_year,
            semester=req_semester,
            results=results,
            missing_staff_ids=missing_ids,
        )

    async def check_availability_for_ranges(
        self, payload: AvailabilityRangesCheckRequest
    ) -> AvailabilityRangesCheckResponse:
        """Verifica traslapes de varios rangos, cargando horarios por periodo."""
        periods_by_range_id = _resolve_ranges_periods(payload)
        earliest = min(payload.ranges, key=lambda item: item.start_datetime)
        req_year, req_semester = periods_by_range_id[earliest.range_id]

        ranges_by_period: dict[tuple[int, int], list[AvailabilityRangeItem]] = {}
        for item in payload.ranges:
            ranges_by_period.setdefault(periods_by_range_id[item.range_id], []).append(
                item
            )

        (
            staff_members,
            missing_ids,
        ) = await schedule_repository.get_staff_members_by_filters(
            self.session,
            staff_ids=payload.staff_ids,
            degree_ids=None,
            faculty_ids=None,
        )
        staff_ids = [staff.id_staff for staff in staff_members]

        staff_contacts: dict[int, tuple[str | None, str | None]] = {}
        for staff in staff_members:
            staff_name = None
            staff_email = None
            if staff.user:
                staff_name = (
                    f"{staff.user.user_name} {staff.user.user_lastname}".strip()
                )
                staff_email = staff.user.user_email
            staff_contacts[staff.id_staff] = (staff_name, staff_email)

        intervals_by_range = {
            item.range_id: list(
                iter_day_intervals(
                    ensure_santiago(item.start_datetime),
                    ensure_santiago(item.end_datetime),
                )
            )
            for item in payload.ranges
        }

        results_by_range: dict[str, list[StaffAvailabilityResult]] = {}
        for (year, semester), ranges in ranges_by_period.items():
            schedules_by_staff = (
                await schedule_repository.get_schedules_by_staff_ids_and_period(
                    self.session, staff_ids, year, semester
                )
            )
            for item in ranges:
                entries: list[StaffAvailabilityResult] = []
                for staff in staff_members:
                    schedule = schedules_by_staff.get(staff.id_staff)
                    blocks = schedule.class_blocks if schedule else []
                    staff_name, staff_email = staff_contacts[staff.id_staff]
                    overlapping_blocks = find_overlapping_blocks(
                        blocks, intervals_by_range[item.range_id]
                    )
                    entries.append(
                        StaffAvailabilityResult(
                            id_staff=staff.id_staff,
                            staff_name=staff_name,
                            staff_email=staff_email,
                            has_schedule=schedule is not None,
                            is_busy=bool(overlapping_blocks),
                            overlapping_blocks=[
                                OverlappingBlockInfo(
                                    block_subject_name=block.block_subject_name,
                                    block_subject_code=block.block_subject_code,
                                    block_weekday=block.block_weekday,
                                    block_start_time=block.block_start_time,
                                    block_end_time=block.block_end_time,
                                )
                                for block in overlapping_blocks
                            ],
                        )
                    )
                results_by_range[item.range_id] = entries

        results = {
            item.range_id: results_by_range[item.range_id] for item in payload.ranges
        }

        return AvailabilityRangesCheckResponse(
            year=req_year,
            semester=req_semester,
            results=results,
            missing_staff_ids=missing_ids,
        )
