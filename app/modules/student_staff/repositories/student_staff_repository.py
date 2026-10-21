"""Repositorio de acceso a datos para el módulo student_staff.

Contiene exclusivamente operaciones sobre los modelos de SQLAlchemy.
No contiene lógica de negocio ni dependencias de capas superiores.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.student_staff.models.student_staff_model import StudentStaff


async def get_student_staff_by_id(
    session: AsyncSession, staff_id: int
) -> StudentStaff | None:
    """Obtiene un laborante por su identificador primario.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        staff_id (int): Identificador del laborante.

    Returns:
        StudentStaff | None: Instancia del modelo o None si no existe.
    """
    return await session.get(StudentStaff, staff_id)
