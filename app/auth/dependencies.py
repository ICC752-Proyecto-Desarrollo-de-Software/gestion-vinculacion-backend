from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth
from loguru import logger
from app.auth.schemas.auth_schema import RoleEnum, StudentStatusEnum, UserResponse

# Esquema de seguridad para extraer el token 'Bearer <token>' del header Authorization
security = HTTPBearer()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> UserResponse:
    """
    Dependencia de FastAPI que valida el token Bearer contra Firebase Admin SDK.

    Flujo:
    1. Extrae el ID token de la cabecera Authorization.
    2. Valida la firma y expiración del token con Firebase.
    3. Clasifica el rol según el dominio de correo institucional:
       - @ufrontera.cl: Rol COORDINADOR (estado Aprobado).
       - @ufromail.cl: Rol LABORANTE (estado inicial Sin Perfil).
       - Cualquier otro: HTTP 403 Forbidden.
    """
    token = credentials.credentials
    try:
        decoded_token = auth.verify_id_token(token)
    except Exception as exc:
        logger.error(f"Error al validar token de Firebase: {exc}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de autenticación inválido o expirado.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    email = decoded_token.get("email", "").lower()
    uid = decoded_token.get("uid", "")
    name = decoded_token.get("name")

    # Clasificación de roles por dominio institucional
    if email.endswith("@ufrontera.cl"):
        role = RoleEnum.COORDINATOR
        user_status = StudentStatusEnum.APPROVED
    elif email.endswith("@ufromail.cl"):
        role = RoleEnum.STUDENT_STAFF
        # Estado inicial para el estudiante antes de completar su perfil en BD
        user_status = StudentStatusEnum.WITHOUT_PROFILE
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: solo se admiten correos institucionales (@ufromail.cl o @ufrontera.cl).",
        )

    return UserResponse(
        uid=uid,
        email=email,
        name=name,
        role=role,
        status=user_status,
    )
