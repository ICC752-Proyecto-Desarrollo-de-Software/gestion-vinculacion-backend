"""Repositorio de acceso a datos para facultades y carreras.

Contiene exclusivamente funciones de propósito único para consultar las tablas
'faculties' y 'degrees'. No contiene lógica de negocio.
"""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty


async def get_all_faculties(session: AsyncSession) -> Sequence[Faculty]:
    """Obtiene el listado completo de facultades ordenadas alfabéticamente por nombre.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.

    Returns:
        Sequence[Faculty]: Lista de facultades encontradas.
    """
    stmt = select(Faculty).order_by(Faculty.faculty_name.asc())
    result = await session.execute(stmt)
    return result.scalars().all()


async def get_faculty_by_id(
    session: AsyncSession, faculty_id: int
) -> Faculty | None:
    """Busca una facultad por su identificador único.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        faculty_id (int): Identificador de la facultad.

    Returns:
        Faculty | None: Instancia de la facultad o None si no existe.
    """
    stmt = select(Faculty).where(Faculty.id_faculty == faculty_id)
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_all_degrees(session: AsyncSession) -> Sequence[Degree]:
    """Obtiene todas las carreras universitarias con su facultad asociada precargada.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.

    Returns:
        Sequence[Degree]: Lista completa de carreras ordenadas alfabéticamente por nombre.
    """
    stmt = (
        select(Degree)
        .options(selectinload(Degree.faculty))
        .order_by(Degree.degree_name.asc())
    )
    result = await session.execute(stmt)
    return result.scalars().all()


async def get_degrees_by_faculty_id(
    session: AsyncSession, faculty_id: int
) -> Sequence[Degree]:
    """Obtiene las carreras que pertenecen a una facultad específica.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        faculty_id (int): Identificador de la facultad.

    Returns:
        Sequence[Degree]: Lista de carreras asociadas a dicha facultad.
    """
    stmt = (
        select(Degree)
        .options(selectinload(Degree.faculty))
        .where(Degree.degree_id_faculty == faculty_id)
        .order_by(Degree.degree_name.asc())
    )
    result = await session.execute(stmt)
    return result.scalars().all()
