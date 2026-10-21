"""Servicio de lógica de negocio para el módulo student_staff."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.student_staff.models.student_staff_model import StudentStaff
from app.modules.student_staff.repositories import student_staff_repository


class StudentStaffService:
    """Servicio de gestión de laborantes."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, staff_id: int) -> StudentStaff | None:
        """Obtiene la información base del laborante por su ID.

        Args:
            staff_id (int): Identificador del laborante.

        Returns:
            StudentStaff | None: Instancia del modelo o None si no existe.
        """
        return await student_staff_repository.get_student_staff_by_id(
            self.session, staff_id
        )
