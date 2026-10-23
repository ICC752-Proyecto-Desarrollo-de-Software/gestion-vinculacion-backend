"""Servicio de negocio para la consulta de la oferta académica (facultades y carreras).

Estructurado mediante métodos de propósito único (Single Responsibility) y
documentación estandarizada.
"""

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.repositories import academic_repository
from app.modules.student_staff.schemas.academic_schema import (
    DegreeResponse,
    FacultyResponse,
)


class AcademicService:
    """Servicio de negocio para gestionar consultas de facultades y carreras."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # --------------------------------------------------------------------------
    # Métodos privados de mapeo (DTO builders)
    # --------------------------------------------------------------------------

    def _build_faculty_response(self, faculty: Faculty) -> FacultyResponse:
        """Construye un DTO FacultyResponse a partir de la entidad Faculty.

        Args:
            faculty (Faculty): Modelo ORM de la facultad.

        Returns:
            FacultyResponse: Esquema de respuesta serializable.
        """
        return FacultyResponse(
            id_faculty=faculty.id_faculty,
            faculty_name=faculty.faculty_name,
            faculty_alias=faculty.faculty_alias,
        )

    def _build_degree_response(self, degree: Degree) -> DegreeResponse:
        """Construye un DTO DegreeResponse a partir de la entidad Degree y su relación.

        Args:
            degree (Degree): Modelo ORM de la carrera.

        Returns:
            DegreeResponse: Esquema de respuesta serializable con datos de facultad.
        """
        return DegreeResponse(
            id_degree=degree.id_degree,
            degree_name=degree.degree_name,
            id_faculty=degree.degree_id_faculty,
            faculty_name=degree.faculty.faculty_name if degree.faculty else None,
            faculty_alias=degree.faculty.faculty_alias if degree.faculty else None,
        )

    # --------------------------------------------------------------------------
    # Métodos privados de validación
    # --------------------------------------------------------------------------

    async def _validate_faculty_exists(self, faculty_id: int) -> Faculty:
        """Verifica que una facultad exista en la base de datos o lanza 404.

        Args:
            faculty_id (int): Identificador de la facultad a validar.

        Returns:
            Faculty: Entidad de la facultad encontrada.

        Raises:
            HTTPException: 404 NOT FOUND si la facultad no existe.
        """
        faculty = await academic_repository.get_faculty_by_id(
            self.session, faculty_id
        )
        if not faculty:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La facultad con id {faculty_id} no existe en el sistema.",
            )
        return faculty

    # --------------------------------------------------------------------------
    # Casos de uso públicos
    # --------------------------------------------------------------------------

    async def list_faculties(self) -> list[FacultyResponse]:
        """Obtiene todas las facultades registradas en el sistema ordenadas alfabéticamente.

        Returns:
            list[FacultyResponse]: Lista de facultades disponibles.
        """
        faculties = await academic_repository.get_all_faculties(self.session)
        return [self._build_faculty_response(f) for f in faculties]

    async def list_degrees(
        self, faculty_id: int | None = None
    ) -> list[DegreeResponse]:
        """Obtiene las carreras, opcionalmente filtradas por facultad.

        Args:
            faculty_id (int | None): Identificador opcional de facultad para filtrar.

        Returns:
            list[DegreeResponse]: Lista de carreras correspondientes.

        Raises:
            HTTPException: 404 NOT FOUND si se especifica un faculty_id inexistente.
        """
        if faculty_id is not None:
            await self._validate_faculty_exists(faculty_id)
            degrees = await academic_repository.get_degrees_by_faculty_id(
                self.session, faculty_id
            )
        else:
            degrees = await academic_repository.get_all_degrees(self.session)

        return [self._build_degree_response(d) for d in degrees]
