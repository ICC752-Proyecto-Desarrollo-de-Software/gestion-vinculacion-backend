from fastapi import Depends, APIRouter, status
from app.auth.guards.auth_guard import auth_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema, UserResponse, StudentProfileCreate

router = APIRouter(
    prefix="/auth",
    tags=["Autenticación"],
)

@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar estado del módulo de autenticación",
)
async def auth_status():
    """Ruta básica para comprobar que el router de autenticación está operativo."""
    return "El módulo de autenticación está funcionando correctamente."

@router.get(
    "/me",
    status_code=status.HTTP_200_OK,
    summary="Obtener la información del usuario autenticado",
)
async def get_authenticated_user_info(user: FirebaseUserSchema = Depends(auth_guard)) -> UserResponse:
    pass

@router.post(
    "/student/profile",
    status_code=status.HTTP_201_CREATED,
    summary="Registrar el perfil del laborante",
)
async def create_student_profile(profile_data: StudentProfileCreate, user: FirebaseUserSchema = Depends(auth_guard)) -> UserResponse:
    pass
