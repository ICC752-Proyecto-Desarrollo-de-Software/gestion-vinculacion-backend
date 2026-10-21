"""Servicio de gestión y verificación de usuarios.

Contiene las reglas de negocio para determinar roles, validar dominios institucionales
y procesar la verificación y segmentación de usuarios autenticados.
"""

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.user_model import User
from app.auth.repositories import auth_repository
from app.auth.schemas.auth_schema import (
    FirebaseUserSchema,
    RoleEnum,
    UserResponse,
)
from app.core.config import settings


def is_coordinator_domain(email: str) -> bool:
    """Verifica si el correo pertenece al dominio institucional de coordinación."""
    return email.endswith(settings.COORDINATOR_VALID_EMAIL)


def is_student_domain(email: str) -> bool:
    """Verifica si el correo pertenece al dominio institucional de estudiantes laborantes."""
    return email.endswith(settings.STUDENT_STAFF_VALID_EMAIL)


def validate_institutional_email(email: str) -> None:
    """Valida que la dirección de correo pertenezca a los dominios institucionales autorizados.

    Raises:
        HTTPException: Si el dominio no está autorizado (código 403).
    """
    if not is_coordinator_domain(email) and not is_student_domain(email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: Dominio de correo no autorizado para esta plataforma.",
        )


def build_coordinator_response(
    user: User, fallback_name: str | None = None
) -> UserResponse:
    """Construye el objeto UserResponse para un usuario con rol de coordinador.

    Args:
        user (User): Modelo del usuario obtenido desde la base de datos.
        fallback_name (Optional[str]): Nombre de respaldo obtenido del token en caso de estar vacío en BD.

    Returns:
        UserResponse: Esquema con los datos formateados del coordinador.
    """
    full_name = f"{user.user_name} {user.user_lastname}".strip()
    return UserResponse(
        email=user.user_email,
        name=full_name or fallback_name,
        role=RoleEnum.COORDINATOR,
    )


def verify_coordinator_access(
    user: User | None, fallback_name: str | None = None
) -> UserResponse:
    """Verifica el acceso del coordinador exigiendo pre-registro en la base de datos.

    Args:
        user (Optional[User]): Usuario cargado desde la BD o None si no existe.
        fallback_name (Optional[str]): Nombre provisto por el proveedor de identidad.

    Returns:
        UserResponse: Esquema de respuesta si el coordinador es válido.

    Raises:
        HTTPException: 403 si el coordinador no está pre-registrado o no tiene el rol asignado.
    """
    if not user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: El usuario coordinador no se encuentra registrado en el sistema.",
        )

    role_type = user.role.role_type if user.role else None
    is_coordinator = (
        role_type in ("coordinador", "coordinacion") or user.coordinator is not None
    )

    if not is_coordinator:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: El usuario no posee el rol de coordinador.",
        )

    return build_coordinator_response(user, fallback_name)


async def verify_user(
    firebase_user: FirebaseUserSchema, session: AsyncSession
) -> UserResponse:
    """Punto de entrada de negocio para la verificación y segmentación de usuarios en GET /verify.

    Args:
        firebase_user (FirebaseUserSchema): Datos del usuario autenticado vía token de Firebase.
        session (AsyncSession): Sesión asíncrona de base de datos.

    Returns:
        UserResponse: Datos del usuario con su rol y estado correspondiente.
    """
    # 1. Validar dominio institucional permitido
    validate_institutional_email(firebase_user.email)

    # 2. Consultar usuario mediante el repositorio
    user = await auth_repository.get_user_by_email(session, firebase_user.email)

    # 3. Flujo Coordinador (@ufrontera.cl) - Requiere pre-registro obligatorio
    if is_coordinator_domain(firebase_user.email):
        return verify_coordinator_access(user, firebase_user.name)

    # 4. Flujo Laborante (@ufromail.cl) - Segmentación y auto-registro
    if not user:
        role = await auth_repository.get_role_by_type(session, "laborante")
        role_id = role.id_role if role else 2

        name_parts = (firebase_user.name or "Estudiante Laborante").split(maxsplit=1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else "Laborante"

        user = await auth_repository.create_user(
            session=session,
            email=firebase_user.email,
            name=first_name,
            lastname=last_name,
            role_id=role_id,
        )
        await session.commit()

    full_name = (
        f"{user.user_name} {user.user_lastname}".strip() if user else firebase_user.name
    )
    return UserResponse(
        email=user.user_email if user else firebase_user.email,
        name=full_name or firebase_user.name,
        role=RoleEnum.STUDENT_STAFF,
    )


def get_role_by_email(email: str) -> RoleEnum | None:
    """Obtiene el rol tentativo basado en el dominio de correo (utilizado por guards básicos)."""
    if is_coordinator_domain(email):
        return RoleEnum.COORDINATOR
    if is_student_domain(email):
        return RoleEnum.STUDENT_STAFF
    return None
