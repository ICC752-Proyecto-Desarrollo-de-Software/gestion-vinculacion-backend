"""Router de endpoints REST para el módulo student_staff."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import auth_guard, coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.student_staff.schemas.student_staff_schema import (
    StaffProfileCreate,
    StaffProfileResponse,
    StaffStatusUpdate,
)
from app.modules.student_staff.services.student_staff_service import StaffService

router = APIRouter(
    prefix="/student-staff",
    tags=["Laborantes"],
)


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar estado del módulo de laborantes",
)
async def staff_module_status() -> dict[str, str]:
    """Comprueba que el router del módulo de laborantes está operativo."""
    return {"status": "ok", "message": "El módulo student_staff está operativo."}


@router.get(
    "/me",
    response_model=StaffProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener perfil y estado del laborante autenticado",
)
async def get_my_staff_profile(
    user: FirebaseUserSchema = Depends(auth_guard),
    db: AsyncSession = Depends(get_db),
) -> StaffProfileResponse:
    """Retorna el perfil del estudiante laborante autenticado.

    Si el usuario aún no ha completado el formulario de perfil, devuelve status 'sin_perfil'.
    """
    service = StaffService(db)
    return await service.get_my_profile(user)


@router.post(
    "/profile",
    response_model=StaffProfileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar perfil de laborante",
)
async def create_staff_profile(
    data: StaffProfileCreate,
    user: FirebaseUserSchema = Depends(auth_guard),
    db: AsyncSession = Depends(get_db),
) -> StaffProfileResponse:
    """Registra los datos personales y académicos del estudiante laborante.

    Crea el registro en student_staff vinculado a la carrera correspondiente y lo deja en estado 'pendiente'.
    """
    service = StaffService(db)
    return await service.create_profile(user, data)


@router.patch(
    "/{staff_id}/status",
    response_model=StaffProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar estado del laborante (Solo Coordinador)",
)
async def update_staff_status(
    staff_id: int,
    data: StaffStatusUpdate,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
) -> StaffProfileResponse:
    """Permite al coordinador aprobar, rechazar o cambiar a pendiente el estado de un laborante por su ID."""
    service = StaffService(db)
    return await service.update_status(staff_id, data)
