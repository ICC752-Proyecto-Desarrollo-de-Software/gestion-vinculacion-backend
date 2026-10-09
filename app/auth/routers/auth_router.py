from fastapi import APIRouter, status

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
    "/staff/role",
    status_code=status.HTTP_200_OK,
    summary="Obtener el rol del personal",
)
async def get_staff_role():
    pass