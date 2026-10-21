"""Módulo de dependencias de seguridad y autorización para FastAPI.

Define los guards de autenticación mediante Firebase y autorización basada en roles
verificados directamente contra la base de datos PostgreSQL.
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.repositories import auth_repository
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.auth.services.auth_service import verify_firebase_token
from app.core.database.session import get_db

security = HTTPBearer()


async def auth_guard(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> FirebaseUserSchema:
    """Verifica la autenticación del usuario mediante token Bearer de Firebase.

    Args:
        credentials (HTTPAuthorizationCredentials): Token JWT Bearer.

    Returns:
        FirebaseUserSchema: Objeto con los datos del usuario autenticado (uid, email, name).

    Raises:
        HTTPException: 401 si el token es inválido o expiró.
    """
    token = credentials.credentials

    decoded_token = verify_firebase_token(token)
    if not decoded_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de autenticación inválido o expirado.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return FirebaseUserSchema(
        uid=decoded_token.get("uid"),
        email=decoded_token.get("email"),
        name=decoded_token.get("name"),
    )


async def coordinator_guard(
    user: FirebaseUserSchema = Depends(auth_guard),
    db: AsyncSession = Depends(get_db),
) -> FirebaseUserSchema:
    """Verifica que el usuario exista en la base de datos y tenga asignado el rol de Coordinador.

    Args:
        user (FirebaseUserSchema): Usuario autenticado vía token.
        db (AsyncSession): Sesión asíncrona de base de datos.

    Returns:
        FirebaseUserSchema: Mismo usuario autenticado si posee el rol requerido en la BD.

    Raises:
        HTTPException: 403 si el usuario no existe en la BD o no tiene rol de coordinador.
    """
    db_user = await auth_repository.get_user_by_email(db, user.email)
    if not db_user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: El usuario no se encuentra registrado en el sistema.",
        )

    role_type = db_user.role.role_type if db_user.role else None
    is_coordinator = (
        role_type in ("coordinador", "coordinacion") or db_user.coordinator is not None
    )

    if not is_coordinator:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: requiere rol de coordinador.",
        )

    return user


async def student_staff_guard(
    user: FirebaseUserSchema = Depends(auth_guard),
    db: AsyncSession = Depends(get_db),
) -> FirebaseUserSchema:
    """Verifica que el usuario exista en la base de datos y tenga asignado el rol de Laborante.

    Args:
        user (FirebaseUserSchema): Usuario autenticado vía token.
        db (AsyncSession): Sesión asíncrona de base de datos.

    Returns:
        FirebaseUserSchema: Mismo usuario autenticado si posee el rol de laborante en la BD.

    Raises:
        HTTPException: 403 si el usuario no existe en la BD o no tiene rol de laborante.
    """
    db_user = await auth_repository.get_user_by_email(db, user.email)
    if not db_user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: El usuario laborante no se encuentra registrado en el sistema.",
        )

    role_type = db_user.role.role_type if db_user.role else None
    if role_type != "laborante":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: requiere rol de laborante.",
        )

    return user
