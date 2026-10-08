from fastapi import Depends, HTTPException, status
from app.auth.dependencies import get_current_user
from app.auth.schemas.auth_schema import RoleEnum, StudentStatusEnum, UserResponse


def require_student_staff(
    current_user: UserResponse = Depends(get_current_user),
) -> UserResponse:
    """
    Guard que restringe el acceso a usuarios con rol de Laborante.

    Verifica que el usuario autenticado tenga el rol de 'laborante',
    independiente del estado de su perfil (útil para el registro inicial).
    """
    if current_user.role != RoleEnum.STUDENT_STAFF:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: se requiere rol de laborante.",
        )
    return current_user


def require_approved_student_staff(
    current_user: UserResponse = Depends(get_current_user),
) -> UserResponse:
    """
    Guard que restringe el acceso exclusivamente a Laborantes con cuenta Aprobada.

    Verifica que:
    1. El usuario tenga el rol de 'laborante'.
    2. Su cuenta se encuentre en estado 'aprobado' por coordinación.

    Si no cumple alguna de las condiciones, lanza HTTP 403 Forbidden.
    """
    if current_user.role != RoleEnum.STUDENT_STAFF:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: se requiere rol de laborante.",
        )

    if current_user.status != StudentStatusEnum.APPROVED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: la cuenta del laborante aún no ha sido aprobada por coordinación.",
        )

    return current_user
