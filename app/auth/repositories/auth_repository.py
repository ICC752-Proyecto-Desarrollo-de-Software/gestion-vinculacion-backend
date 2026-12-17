"""Repositorio de acceso a datos para el módulo auth.

Contiene exclusivamente operaciones CRUD sobre los modelos de SQLAlchemy.
No contiene lógica de negocio ni dependencias de capas superiores.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.models.role_model import Role
from app.auth.models.user_model import User


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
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


async def get_role_by_type(session: AsyncSession, role_type: str) -> Role | None:
    """Busca un rol por su tipo descriptivo (ej: 'coordinador', 'laborante').

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        role_type (str): Nombre del tipo de rol.

    Returns:
        Role | None: Instancia del rol o None si no existe.
    """
    stmt = select(Role).where(Role.role_type == role_type)
    result = await session.execute(stmt)
    return result.scalars().first()


async def create_user(
    session: AsyncSession,
    email: str,
    name: str,
    lastname: str,
    role_id: int,
    phone: str | None = None,
) -> User:
    """Crea y persiste un nuevo usuario en la tabla users.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        email (str): Correo institucional del usuario.
        name (str): Nombre de pila.
        lastname (str): Apellido(s).
        role_id (int): ID del rol asignado.
        phone (str | None): Teléfono opcional.

    Returns:
        User: Instancia persistida del usuario.
    """
    user = User(
        user_name=name,
        user_lastname=lastname,
        user_email=email,
        user_phone=phone,
        user_id_role=role_id,
    )
    session.add(user)
    await session.flush()
    await session.refresh(user, attribute_names=["role", "coordinator"])
    return user
