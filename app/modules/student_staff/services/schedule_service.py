"""Servicio de negocio para la gestión de disponibilidad horaria y parseo de horarios."""

import io
import re
from datetime import time
from html.parser import HTMLParser

from fastapi import HTTPException, UploadFile, status
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.student_staff.models.academic_schedule_model import AcademicSchedule
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.models.student_staff_model import StudentStaff
from app.modules.student_staff.repositories import schedule_repository
from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    AvailabilityCheckRequest,
    AvailabilityCheckResponse,
    ClassBlockCreate,
    OverlappingBlockInfo,
    StaffAvailabilityResult,
)


class HTMLScheduleParser(HTMLParser):
    """Parser para extraer celdas de horarios desde planillas HTML .xls de la Intranet."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._current_row: list[str] = []
        self._current_cell: list[str] = []
        self._in_cell: bool = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in ("td", "th"):
            self._in_cell = True
            self._current_cell = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th"):
            self._in_cell = False
            cell_text = "".join(self._current_cell).strip()
            self._current_row.append(cell_text)
        elif t == "tr":
            if any(self._current_row):
                self.rows.append(self._current_row)
            self._current_row = []

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._current_cell.append(data)


class ScheduleService:
    """Servicio para procesar horarios académicos y consultar disponibilidad."""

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

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _get_staff_or_raise(self, email: str) -> StudentStaff:
        """Valida que el usuario tenga un perfil de laborante registrado."""
        staff = await schedule_repository.get_student_staff_by_email(self.session, email)
        if not staff:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El usuario autenticado no posee un perfil de laborante activo.",
            )
        return staff

    def _parse_time(self, val: str | time) -> time:
        """Convierte cadenas 'HH:MM' o 'HH:MM:SS' a objetos datetime.time."""
        if isinstance(val, time):
            return val
        clean_val = str(val).strip()
        parts = clean_val.split(":")
        if len(parts) >= 2:
            return time(hour=int(parts[0]), minute=int(parts[1]))
        raise ValueError(f"Formato de hora no válido: {val}")

    def parse_excel_schedule(self, file_bytes: bytes) -> list[ClassBlockCreate]:
        """Procesa planillas .xlsx estructuradas o archivos .xls exportados de Intranet."""
        try:
            from openpyxl import load_workbook

            workbook = load_workbook(filename=io.BytesIO(file_bytes), data_only=True)
            sheet = workbook.active
            if sheet is None:
                raise ValueError("La planilla Excel no contiene hojas activas.")

            blocks: list[ClassBlockCreate] = []
            for row in sheet.iter_rows(min_row=2, values_only=True):
                if not row or not any(row):
                    continue

                try:
                    subject_name = str(row[0]).strip() if row[0] is not None else ""
                    subject_code = str(row[1]).strip() if row[1] is not None else ""
                    weekday = int(row[2])

                    start_t = self._parse_time(row[3])
                    end_t = self._parse_time(row[4])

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
                    logger.warning(f"Omitiendo fila inválida en Excel: {err}")
                    continue

            if blocks:
                return blocks
        except (ValueError, TypeError, KeyError, ImportError) as err:
            logger.info(f"Fallo al abrir con openpyxl, intentando parser HTML de Intranet: {err}")

        # Intento de parseo como HTML (.xls exportado por Intranet UFRO)
        try:
            content_str = file_bytes.decode("utf-8", errors="ignore")
            parser = HTMLScheduleParser()
            parser.feed(content_str)

            if not parser.rows:
                raise ValueError("No se encontraron filas estructuradas en el documento.")

            return self._parse_intranet_html_rows(parser.rows)
        except (ValueError, TypeError, IndexError) as err:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No se pudo procesar el archivo de horario provisto: {err}",
            ) from err

    def _parse_intranet_html_rows(self, rows: list[list[str]]) -> list[ClassBlockCreate]:
        """Extrae los bloques de clase a partir de la matriz de celdas HTML."""
        blocks: list[ClassBlockCreate] = []
        for row in rows:
            if len(row) < 5:
                continue

            text_row = " ".join(row).upper()
            if "ASIGNATURA" in text_row or "HORA" in text_row:
                continue

            # Buscar patrón de día (Lunes..Domingo) y rango de horas (08:30 - 09:30)
            weekday = None
            for name, code in self.WEEKDAY_MAP.items():
                if name in text_row:
                    weekday = code
                    break

            time_match = re.search(r"(\d{1,2}:\d{2})\s*[-aA]\s*(\d{1,2}:\d{2})", text_row)
            if weekday and time_match:
                try:
                    start_t = self._parse_time(time_match.group(1))
                    end_t = self._parse_time(time_match.group(2))
                    subject_name = row[0].strip() if row[0] else "Asignatura"
                    subject_code = row[1].strip() if len(row) > 1 and row[1] else "INF"

                    blocks.append(
                        ClassBlockCreate(
                            block_subject_name=subject_name,
                            block_subject_code=subject_code,
                            block_weekday=weekday,
                            block_start_time=start_t,
                            block_end_time=end_t,
                        )
                    )
                except (ValueError, TypeError) as err:
                    logger.warning(f"Error parseando fila HTML de horario: {err}")
                    continue

        if not blocks:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se encontraron bloques de clases válidos en la planilla.",
            )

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

    async def get_schedule_by_staff_id(
        self, staff_id: int, year: int, semester: int
    ) -> AcademicScheduleResponse:
        """Permite a la Coordinación consultar el horario de cualquier laborante."""
        schedule = await schedule_repository.get_schedule_by_staff_and_period(
            self.session, staff_id, year, semester
        )
        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"El laborante con ID {staff_id} no posee horario para {year}-{semester}.",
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
        """Procesa y guarda el archivo de horario (.xlsx o .xls)."""
        filename = (file.filename or "").lower()
        if not (filename.endswith(".xlsx") or filename.endswith(".xls")):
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
        self, user: FirebaseUserSchema, year: int, semester: int, comments: str | None
    ) -> AcademicScheduleResponse:
        """Actualiza o borra únicamente el comentario/nota del horario."""
        staff = await self._get_staff_or_raise(user.email)
        schedule = await schedule_repository.get_schedule_by_staff_and_period(
            self.session, staff.id_staff, year, semester
        )

        if not schedule:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe un horario registrado para el periodo {year}-{semester}.",
            )

        schedule.schedule_comments = comments
        await self.session.commit()

        res = await schedule_repository.get_schedule_by_staff_and_period(
            self.session, staff.id_staff, year, semester
        )
        assert res is not None
        return AcademicScheduleResponse.model_validate(res)

    async def check_availability(
        self, req: AvailabilityCheckRequest
    ) -> AvailabilityCheckResponse:
        """Verifica la disponibilidad de laborantes para la programación de actividades."""
        year = req.year or req.start_datetime.year
        semester = req.semester or (1 if req.start_datetime.month <= 7 else 2)

        # Determinar día de la semana (ISO: 1=Lunes..7=Domingo) y rango de hora
        weekday = req.start_datetime.isoweekday()
        start_t = req.start_datetime.time()
        end_t = req.end_datetime.time()

        # Construir consulta de laborantes
        stmt = select(StudentStaff).options(selectinload(StudentStaff.user))

        if req.staff_ids:
            stmt = stmt.where(StudentStaff.id_staff.in_(req.staff_ids))
        elif req.degree_id:
            stmt = stmt.where(StudentStaff.staff_id_degree == req.degree_id)
        elif req.faculty_id:
            stmt = stmt.join(Degree).join(Faculty).where(Faculty.id_faculty == req.faculty_id)

        res = await self.session.execute(stmt)
        staff_list = res.scalars().all()

        found_ids = {s.id_staff for s in staff_list}
        missing_ids = [sid for sid in (req.staff_ids or []) if sid not in found_ids]

        results: list[StaffAvailabilityResult] = []

        for staff in staff_list:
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

            results.append(
                StaffAvailabilityResult(
                    staff_id=staff.id_staff,
                    user_name=staff.user.user_name if staff.user else "",
                    user_lastname=staff.user.user_lastname if staff.user else "",
                    user_email=staff.user.user_email if staff.user else "",
                    busy=len(overlapping_blocks) > 0,
                    overlapping_blocks=overlapping_blocks,
                )
            )

        return AvailabilityCheckResponse(
            checked_period={"year": year, "semester": semester},
            results=results,
            missing_staff_ids=missing_ids,
        )
