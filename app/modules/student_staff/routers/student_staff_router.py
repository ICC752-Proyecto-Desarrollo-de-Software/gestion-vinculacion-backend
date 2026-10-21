"""Router de endpoints REST para el módulo student_staff."""

from fastapi import APIRouter, status

router = APIRouter(
    prefix="/student-staff",
    tags=["Laborantes"],
)


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar estado del módulo de laborantes",
)
async def student_staff_status() -> dict[str, str]:
    """Comprueba que el router del módulo de laborantes está operativo."""
    return {"status": "ok", "message": "El módulo student_staff está operativo."}
