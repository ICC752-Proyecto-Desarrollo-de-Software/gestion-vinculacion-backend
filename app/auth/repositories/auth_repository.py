"""Repositorio de acceso a datos para el módulo auth.

Contiene exclusivamente operaciones CRUD sobre los modelos de SQLAlchemy.
No contiene lógica de negocio ni dependencias de capas superiores.
"""

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.models.coordinator_model import Coordinator
from app.auth.models.role_model import Role
from app.auth.models.user_model import User


async def get_user_by_email(session: AsyncSession, email: str) -> Optional[User]:
    """Obtiene un usuario por su correo electrónico incluyendo sus relaciones role y coordinator.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        email (str): Correo electrónico del usuario a buscar.

    Returns:
        Optional[User]: Instancia del usuario con sus relaciones cargadas o None si no existe.
    """
    query = (
        select(User)
        .options(selectinload(User.role), selectinload(User.coordinator))
        .where(User.user_email == email)
    )
    result = await session.execute(query)
    return result.scalars().first()
