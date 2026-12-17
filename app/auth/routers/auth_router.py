from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import auth_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema, UserResponse
from app.auth.services.user_service import verify_user
from app.core.database.session import get_db

router = APIRouter(
    prefix="/auth",
    tags=["Autenticación"],
)


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar estado del módulo de autenticación",
)
async def auth_status() -> str:
    """Ruta básica para comprobar que el router de autenticación está operativo."""
    return "El módulo de autenticación está funcionando correctamente."


@router.get(
    "/verify",
    status_code=status.HTTP_200_OK,
    summary="Obtener la información del usuario autenticado",
)
async def get_authenticated_user_info(
    user: FirebaseUserSchema = Depends(auth_guard),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    """Retorna la información del usuario autenticado y su rol."""
    return await verify_user(user, db)
