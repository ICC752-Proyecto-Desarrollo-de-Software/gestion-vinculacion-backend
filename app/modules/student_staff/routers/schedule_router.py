"""Router de endpoints REST para la gestión de disponibilidad horaria de laborantes."""

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    AvailabilityCheckRequest,
    AvailabilityCheckResponse,
    CommentUpdate,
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
    year: int = Query(..., ge=2000, le=2100, description="Año académico (ej: 2026)"),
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
    summary="Cargar horario académico mediante archivo Excel (.xlsx) o HTML de Intranet",
)
async def upload_availability_excel(
    year: int = Form(..., ge=2000, le=2100, description="Año académico (ej: 2026)"),
    semester: int = Form(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    comments: str | None = Form(None, description="Comentarios opcionales"),
    file: UploadFile = File(
        ..., description="Archivo de horario en formato .xlsx o HTML de Intranet"
    ),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Procesa el Excel/HTML de horario, extrae los bloques y reemplaza registros previos del periodo."""
    service = ScheduleService(db)
    return await service.upload_schedule_excel(user, file, year, semester, comments)


@router.put(
    "/availability",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_200_OK,
    summary="Reemplazar/actualizar bloques de horario del periodo",
)
async def update_availability(
    year: int = Query(..., ge=2000, le=2100, description="Año académico (ej: 2026)"),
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


@router.patch(
    "/availability/comment",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar únicamente el comentario u observaciones del horario",
)
async def update_availability_comment(
    year: int = Query(..., ge=2000, le=2100, description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    payload: CommentUpdate = ...,
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Modifica la nota/comentario asignado al horario sin alterar los bloques de clase."""
    service = ScheduleService(db)
    return await service.update_schedule_comments_only(
        user, year, semester, payload.schedule_comments
    )


@router.delete(
    "/availability/comment",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_200_OK,
    summary="Eliminar el comentario del horario (dejar en null)",
)
async def delete_availability_comment(
    year: int = Query(..., ge=2000, le=2100, description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Limpia el comentario del horario del laborante autenticado dejándolo en null."""
    service = ScheduleService(db)
    return await service.delete_schedule_comments(user, year, semester)


@router.get(
    "/availability/staff/{staff_id}",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar horario y disponibilidad de un laborante por ID (Coordinador)",
)
async def get_staff_availability_by_id(
    staff_id: int,
    year: int = Query(..., ge=2000, le=2100, description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    user: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Permite a un coordinador visualizar el horario completo y comentarios de un laborante."""
    service = ScheduleService(db)
    return await service.get_schedule_by_staff_id(staff_id, year, semester)


@router.post(
    "/availability/check",
    response_model=AvailabilityCheckResponse,
    status_code=status.HTTP_200_OK,
    summary="Verificación masiva de disponibilidad y traslapes de horario (Coordinador)",
)
async def check_batch_availability(
    payload: AvailabilityCheckRequest,
    user: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
) -> AvailabilityCheckResponse:
    """Verifica en lote la disponibilidad de laborantes para un rango de fecha/hora dado."""
    service = ScheduleService(db)
    return await service.check_batch_availability(payload)
