from fastapi import Depends, HTTPException, status
from app.auth.dependencies import get_current_user
from app.auth.schemas.auth_schema import RoleEnum, UserResponse


def require_coordinator(
    current_user: UserResponse = Depends(get_current_user),
) -> UserResponse:
    """
    Guard que restringe el acceso exclusivamente a usuarios con rol de Coordinador.

    Verifica que el usuario autenticado (obtenido mediante get_current_user)
    tenga el rol de 'coordinador'. Si no cumple la condición, lanza HTTP 403 Forbidden.
    """
    if current_user.role != RoleEnum.COORDINATOR:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: se requiere rol de coordinador.",
        )
    return current_user
