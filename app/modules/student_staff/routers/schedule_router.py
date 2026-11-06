"""Endpoints para la gestión de disponibilidad horaria y horarios de laborantes."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    AvailabilityCheckRequest,
    AvailabilityCheckResponse,
    ScheduleCommentUpdate,
    ScheduleUpdate,
)
from app.modules.student_staff.services.schedule_service import ScheduleService

router = APIRouter(prefix="/availability", tags=["Laborantes - Disponibilidad Horaria"])


@router.get("", response_model=AcademicScheduleResponse, status_code=status.HTTP_200_OK)
async def get_my_schedule(
    year: int = Query(..., description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Obtiene el horario y bloques registrados del laborante autenticado para un periodo."""
    service = ScheduleService(db)
    return await service.get_my_schedule(user, year, semester)


@router.post(
    "/upload",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_schedule_excel(
    file: Annotated[
        UploadFile, File(description="Planilla Excel (.xlsx o .xls) de Intranet")
    ],
    year: int = Query(..., description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    comments: str | None = Query(
        None, description="Comentarios opcionales sobre el horario"
    ),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Procesa y almacena la disponibilidad extraída de la planilla Excel de un laborante."""
    service = ScheduleService(db)
    return await service.upload_schedule_excel(user, file, year, semester, comments)


@router.put("", response_model=AcademicScheduleResponse, status_code=status.HTTP_200_OK)
async def update_my_schedule(
    body: ScheduleUpdate,
    year: int = Query(..., description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Permite al laborante actualizar manualmente sus bloques de clases ocupadas."""
    service = ScheduleService(db)
    return await service.update_my_schedule(
        user, year, semester, body.blocks, body.schedule_comments
    )


@router.patch(
    "/comment", response_model=AcademicScheduleResponse, status_code=status.HTTP_200_OK
)
async def update_schedule_comment(
    body: ScheduleCommentUpdate,
    year: int = Query(..., description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Permite al laborante modificar o agregar una nota/comentario a su horario."""
    service = ScheduleService(db)
    return await service.update_schedule_comment(
        user, year, semester, body.schedule_comments
    )


@router.delete(
    "/comment", response_model=AcademicScheduleResponse, status_code=status.HTTP_200_OK
)
async def delete_schedule_comment(
    year: int = Query(..., description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    user: FirebaseUserSchema = Depends(student_staff_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Permite al laborante eliminar el comentario o nota de su horario."""
    service = ScheduleService(db)
    return await service.update_schedule_comment(user, year, semester, None)


@router.get(
    "/staff/{staff_id}",
    response_model=AcademicScheduleResponse,
    status_code=status.HTTP_200_OK,
)
async def get_schedule_by_staff_id(
    staff_id: int,
    year: int = Query(..., description="Año académico (ej: 2026)"),
    semester: int = Query(..., ge=1, le=2, description="Semestre académico (1 o 2)"),
    _: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
) -> AcademicScheduleResponse:
    """Permite a la Coordinación consultar el horario registrado de cualquier laborante."""
    service = ScheduleService(db)
    return await service.get_schedule_by_staff_id(staff_id, year, semester)


@router.post(
    "/check",
    response_model=AvailabilityCheckResponse,
    status_code=status.HTTP_200_OK,
)
async def check_availability(
    body: AvailabilityCheckRequest,
    _: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
) -> AvailabilityCheckResponse:
    """Permite a la Coordinación comprobar qué laborantes están disponibles para una actividad."""
    service = ScheduleService(db)
    return await service.check_availability(body)
