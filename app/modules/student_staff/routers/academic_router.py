"""Router de endpoints REST para el catálogo académico (facultades y carreras)."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.session import get_db
from app.modules.student_staff.schemas.academic_schema import (
    DegreeResponse,
    FacultyResponse,
)
from app.modules.student_staff.services.academic_service import AcademicService

router = APIRouter(
    prefix="/academic",
    tags=["Catálogo Académico"],
)


@router.get(
    "/faculties",
    response_model=list[FacultyResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar facultades de la universidad",
)
async def list_faculties(
    db: AsyncSession = Depends(get_db),
) -> list[FacultyResponse]:
    """Obtiene el listado completo de facultades universitarias disponibles."""
    service = AcademicService(db)
    return await service.list_faculties()


@router.get(
    "/degrees",
    response_model=list[DegreeResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar carreras universitarias con filtro opcional por facultad",
)
async def list_degrees(
    faculty_id: int | None = Query(
        None,
        description="ID de la facultad para filtrar las carreras pertenecientes a ella",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[DegreeResponse]:
    """Obtiene el listado de carreras universitarias.

    Permite filtrar opcionalmente por facultad a través del query param `faculty_id`.
    Si el `faculty_id` no existe, retorna error 404.
    """
    service = AcademicService(db)
    return await service.list_degrees(faculty_id=faculty_id)
