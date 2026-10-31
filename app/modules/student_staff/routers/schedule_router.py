"""Router de endpoints REST para la gestión de disponibilidad horaria de laborantes."""

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    ScheduleUpdate,
)
from app.modules.student_staff.services.schedule_service import ScheduleService

router = APIRouter(
    prefix="/student-staff",
    tags=["Laborantes - Disponibilidad Horaria"],
)


@router.get(
    "/availability",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar disponibilidad/horario del laborante autenticado",
)
async def get_my_availability(
    year: int = Query(..., description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Retorna los bloques de horario ocupados del laborante para el periodo especificado."""
    service = ScheduleService(db)
    return await service.get_my_schedule(user, year, semester)


@router.post(
    "/availability/upload",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Cargar horario académico mediante archivo Excel (.xlsx)",
)
async def upload_availability_excel(
    year: int = Form(..., description="Año académico (ej: 2026)"),
    semester: int = Form(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    comments: str | None = Form(None, description="Comentarios opcionales"),
    file: UploadFile = File(..., description="Archivo de horario en formato .xlsx"),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Procesa el Excel de horario, extrae los bloques y reemplaza registros previos del periodo."""
    service = ScheduleService(db)
    return await service.upload_schedule_excel(user, file, year, semester, comments)


@router.put(
    "/availability",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_200_OK,
    summary="Reemplazar/actualizar bloques de horario del periodo",
)
async def update_availability(
    year: int = Query(..., description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    payload: ScheduleUpdate = ...,
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Actualiza manualmente la lista de bloques de horario garantizando consistencia e idempotencia."""
    service = ScheduleService(db)
    return await service.update_my_schedule(
        user, year, semester, payload.blocks, payload.schedule_comments
    )
