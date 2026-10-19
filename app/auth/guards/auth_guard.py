"""
Módulo de dependencias de seguridad y autorización para FastAPI.
Define los guards de autenticación mediante Firebase y autorización basada en roles para la protección de endpoints.
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.schemas.auth_schema import FirebaseUserSchema, RoleEnum
from app.auth.services.auth_service import verify_firebase_token
from app.auth.services.user_service import get_role_by_email

security = HTTPBearer()


async def auth_guard(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> FirebaseUserSchema:
    """
    Verifica la autenticación del usuario mediante token Bearer de Firebase.
    Extrae y valida el token JWT contra Firebase Authentication y obtiene la información básica del usuario.
    Args:
        credentials (HTTPAuthorizationCredentials): Credenciales Bearer provistas en la cabecera 'Authorization' de la petición.
    Returns:
        FirebaseUserSchema: Objeto con los datos del usuario autenticado (uid, email).
    Raises:
        HTTPException: Si el token es inválido, ha expirado o no pudo verificarse
            (código 401 UNAUTHORIZED).
    """
    token = credentials.credentials

    decoded_token = verify_firebase_token(token)
    if not decoded_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de autenticación inválido o expirado.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    firebase_user = FirebaseUserSchema(
        uid=decoded_token.get("uid"),
        email=decoded_token.get("email"),
        name=decoded_token.get("name"),
    )

    return firebase_user


async def coordinator_guard(
    user: FirebaseUserSchema = Depends(auth_guard),
) -> FirebaseUserSchema:
    """
    Verifica que el usuario autenticado tenga el rol de Coordinador.
    Subdependencia que requiere previamente la validación de `auth_guard` y comprueba los permisos del rol en la base de datos.
    Args:
        user (FirebaseUserSchema): Usuario autenticado inyectado por `auth_guard`.
    Returns:
        FirebaseUserSchema: Mismo usuario autenticado si posee el rol requerido.
    Raises:
        HTTPException: Si el usuario no cuenta con el rol de coordinador
            (código 403 FORBIDDEN).
    """
    if get_role_by_email(user.email) != RoleEnum.COORDINATOR:
        raise HTTPException(
            status_code=403, detail="Acceso denegado: requiere rol de coordinador."
        )
    return user


async def student_staff_guard(
    user: FirebaseUserSchema = Depends(auth_guard),
) -> FirebaseUserSchema:
    """
    Verifica que el usuario autenticado tenga el rol de Laborante (Student Staff).
    Subdependencia que requiere previamente la validación de `auth_guard` y comprueba los permisos del rol en la base de datos.
    Args:
        user (FirebaseUserSchema): Usuario autenticado inyectado por `auth_guard`.
    Returns:
        FirebaseUserSchema: Mismo usuario autenticado si posee el rol requerido.
    Raises:
        HTTPException: Si el usuario no cuenta con el rol de laborante
            (código 403 FORBIDDEN).
    """
    if get_role_by_email(user.email) != RoleEnum.STUDENT_STAFF:
        raise HTTPException(
            status_code=403, detail="Acceso denegado: requiere rol de laborante."
        )
    return user
