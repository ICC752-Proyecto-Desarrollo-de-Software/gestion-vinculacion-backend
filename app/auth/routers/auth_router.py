from fastapi import Depends, APIRouter, status

from app.auth.guards.auth_guard import auth_guard, coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import (
    FirebaseUserSchema,
    RoleEnum,
    StudentProfileCreate,
    StudentStatusEnum,
    StudentStatusUpdate,
    UserResponse,
)
from app.auth.services.user_service import get_role_by_email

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
    "/verify",
    status_code=status.HTTP_200_OK,
    summary="Obtener la información del usuario autenticado",
)
async def get_authenticated_user_info(
    user: FirebaseUserSchema = Depends(auth_guard),
) -> UserResponse:
    """
    Retorna la información del usuario autenticado, su rol y su estado de cuenta.

    Nota: Opera como placeholder mientras la Célula 1 finaliza los modelos de base de datos.
    """
    role = get_role_by_email(user.email)

    return UserResponse(
        email=user.email,
        name=user.name,
        role=role,
        status=None,
    )

@router.post(
    "/student/profile",
    status_code=status.HTTP_201_CREATED,
    summary="Registrar el perfil del laborante",
)
async def create_student_profile(
    profile_data: StudentProfileCreate,
    user: FirebaseUserSchema = Depends(auth_guard),
) -> UserResponse:
    """
    Registra los datos personales y académicos del estudiante laborante.

    Nota: Placeholder que simula el cambio de estado a 'pendiente' mientras
    la Célula 1 implementa la persistencia en PostgreSQL con SQLAlchemy.
    """
    # Placeholder mientras se conecta la BD:
    # Aquí se guardarán en la base de datos los campos: rut, birth_date, phone,
    # enrollment_number, faculty y career.
    return UserResponse(
        email=user.email,
        name=profile_data.full_name,
        role=RoleEnum.STUDENT_STAFF,
        status=StudentStatusEnum.PENDING,
    )

@router.get(
    "/student/profile",
    status_code=status.HTTP_200_OK,
    summary="Obtener el perfil del laborante",
)
async def get_student_profile( 
    user: FirebaseUserSchema = Depends(auth_guard),
) -> StudentProfileCreate:
    """
    Retorna los datos del perfil del estudiante laborante.

    Nota: Placeholder que simula la recuperación de datos mientras
    la Célula 1 implementa la persistencia en PostgreSQL con SQLAlchemy.
    """
    # Placeholder mientras se conecta la BD:
    return StudentProfileCreate(
        full_name="Estudiante Laborante",
        rut="12345678-9",
        birth_date="2000-01-01",
        phone="+56912345678",
        enrollment_number="20230001",
        faculty="Facultad de Ingeniería y Ciencias",
        career="Ingeniería en Computación e Informática",
    )

@router.patch(
    "/student/{email}/status",
    status_code=status.HTTP_200_OK,
    summary="Actualizar el estado de la cuenta de un laborante (Solo Coordinador)",
)
async def update_student_status(
    email: str,
    status_data: StudentStatusUpdate,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> UserResponse:
    """
    Permite a un coordinador aprobar o rechazar la cuenta de un estudiante laborante.

    Nota: Opera como placeholder mientras la Célula 1 finaliza los modelos de base de datos.
    """
    # Placeholder mientras se conecta la BD:
    # student = db.query(User).filter(User.email == email).first()
    # student.status = status_data.status
    # db.commit()
    return UserResponse(
        email=email,
        name="Estudiante Laborante",
        role=RoleEnum.STUDENT_STAFF,
        status=status_data.status,
    )
