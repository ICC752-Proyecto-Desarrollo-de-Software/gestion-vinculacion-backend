from fastapi import Depends, APIRouter, status
from app.auth.guards.auth_guard import auth_guard, coordinator_guard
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
    "/me",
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

    # Placeholder mientras se conecta la BD:
    # Si es coordinador -> aprobado.
    # Si es laborante -> 'sin_perfil' para que el frontend despliegue el formulario de registro.
    user_status = (
        StudentStatusEnum.APPROVED
        if role == RoleEnum.COORDINATOR
        else StudentStatusEnum.WITHOUT_PROFILE
    )

    # Genera un nombre provisional a partir del correo si no viene de la BD
    generated_name = user.email.split("@")[0].replace(".", " ").title()

    return UserResponse(
        uid=user.uid,
        email=user.email,
        name=generated_name,
        role=role,
        status=user_status,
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
        uid=user.uid,
        email=user.email,
        name=profile_data.full_name,
        role=RoleEnum.STUDENT_STAFF,
        status=StudentStatusEnum.PENDING,
    )

@router.patch(
    "/student/{student_id}/status",
    status_code=status.HTTP_200_OK,
    summary="Actualizar el estado de la cuenta de un laborante (Solo Coordinador)",
)
async def update_student_status(
    student_id: str,
    status_data: StudentStatusUpdate,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> UserResponse:
    """
    Permite a un coordinador aprobar o rechazar la cuenta de un estudiante laborante.

    Nota: Opera como placeholder mientras la Célula 1 finaliza los modelos de base de datos.
    """
    # Placeholder mientras se conecta la BD:
    # student = db.query(User).filter(User.uid == student_id).first()
    # student.status = status_data.status
    # db.commit()
    return UserResponse(
        uid=student_id,
        email=f"laborante.{student_id[:6]}@ufromail.cl",
        name="Estudiante Laborante",
        role=RoleEnum.STUDENT_STAFF,
        status=status_data.status,
    )
