"""Repositorio de acceso a datos para el módulo student_staff.

Contiene exclusivamente operaciones sobre los modelos de SQLAlchemy.
No contiene lógica de negocio ni dependencias de capas superiores.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.models.role_model import Role
from app.auth.models.user_model import User
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)


async def get_staff_by_id(
    session: AsyncSession, staff_id: int
) -> StudentStaff | None:
    """Obtiene un laborante por su ID primario cargando sus relaciones de carrera, facultad y usuario.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        staff_id (int): Identificador del laborante.

    Returns:
        StudentStaff | None: Instancia con relaciones cargadas o None si no existe.
    """
    stmt = (
        select(StudentStaff)
        .options(
            selectinload(StudentStaff.degree).selectinload(Degree.faculty),
            selectinload(StudentStaff.user),
        )
        .where(StudentStaff.id_staff == staff_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_staff_by_user_id(
    session: AsyncSession, user_id: int
) -> StudentStaff | None:
    """Obtiene el registro de laborante asociado a un usuario específico.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        user_id (int): Identificador de la tabla users.

    Returns:
        StudentStaff | None: Instancia de laborante si existe.
    """
    stmt = (
        select(StudentStaff)
        .options(
            selectinload(StudentStaff.degree).selectinload(Degree.faculty),
            selectinload(StudentStaff.user),
        )
        .where(StudentStaff.staff_id_user == user_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_staff_by_email(
    session: AsyncSession, email: str
) -> StudentStaff | None:
    """Obtiene el registro de laborante a través del correo institucional del usuario.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        email (str): Correo del laborante.

    Returns:
        StudentStaff | None: Instancia del laborante o None si no existe.
    """
    stmt = (
        select(StudentStaff)
        .join(StudentStaff.user)
        .options(
            selectinload(StudentStaff.degree).selectinload(Degree.faculty),
            selectinload(StudentStaff.user),
        )
        .where(User.user_email == email)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_staff_by_rut(
    session: AsyncSession, rut: str
) -> StudentStaff | None:
    """Busca un laborante por su RUT.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        rut (str): RUT del laborante.

    Returns:
        StudentStaff | None: Instancia del laborante si existe.
    """
    stmt = select(StudentStaff).where(StudentStaff.staff_rut == rut)
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_staff_by_enrollment(
    session: AsyncSession, enrollment: str
) -> StudentStaff | None:
    """Busca un laborante por su matrícula.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        enrollment (str): Matrícula UFRO.

    Returns:
        StudentStaff | None: Instancia del laborante si existe.
    """
    stmt = select(StudentStaff).where(
        StudentStaff.staff_enrollment_number == enrollment
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_degree_by_id(
    session: AsyncSession, degree_id: int
) -> Degree | None:
    """Obtiene una carrera por su ID, incluyendo la facultad asociada.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        degree_id (int): Identificador de la carrera.

    Returns:
        Degree | None: Instancia de la carrera o None si no existe.
    """
    stmt = (
        select(Degree)
        .options(selectinload(Degree.faculty))
        .where(Degree.id_degree == degree_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_role_by_type(
    session: AsyncSession, role_type: str
) -> Role | None:
    """Obtiene un rol por su tipo descriptivo (ej: 'laborante').

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        role_type (str): Nombre del tipo de rol.

    Returns:
        Role | None: Rol encontrado o None si no existe.
    """
    stmt = select(Role).where(Role.role_type == role_type)
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_user_by_email(
    session: AsyncSession, email: str
) -> User | None:
    """Obtiene un usuario por su correo electrónico.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        email (str): Correo institucional.

    Returns:
        User | None: Instancia del usuario o None si no existe.
    """
    stmt = select(User).where(User.user_email == email)
    result = await session.execute(stmt)
    return result.scalars().first()


async def create_staff_user(
    session: AsyncSession,
    email: str,
    name: str,
    lastname: str,
    phone: str | None,
    role_id: int,
) -> User:
    """Crea un nuevo registro de usuario en PostgreSQL para un laborante.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        email (str): Correo electrónico del usuario.
        name (str): Nombre.
        lastname (str): Apellido.
        phone (str | None): Teléfono.
        role_id (int): Identificador del rol laborante.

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
    return user


async def create_staff_profile(
    session: AsyncSession, staff: StudentStaff
) -> StudentStaff:
    """Persiste un nuevo perfil de laborante en la base de datos.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        staff (StudentStaff): Instancia del modelo a registrar.

    Returns:
        StudentStaff: Instancia persistida con ID generado.
    """
    session.add(staff)
    await session.flush()
    await session.refresh(staff, attribute_names=["degree"])
    return staff


async def update_staff_status(
    session: AsyncSession, staff: StudentStaff, new_status: StaffStatus
) -> StudentStaff:
    """Actualiza el estado de aprobación de un laborante.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        staff (StudentStaff): Instancia del laborante a actualizar.
        new_status (StaffStatus): Nuevo estado de laborante.

    Returns:
        StudentStaff: Instancia actualizada.
    """
    staff.staff_status = new_status
    await session.flush()
    return staff


async def get_all_staff(
    session: AsyncSession,
    statuses: list[StaffStatus] | None = None,
) -> list[StudentStaff]:
    """Obtiene todos los laborantes registrados con sus relaciones cargadas.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        statuses (list[StaffStatus] | None): Lista opcional de estados para filtrar.

    Returns:
        list[StudentStaff]: Lista de entidades StudentStaff persistidas.
    """
    stmt = (
        select(StudentStaff)
        .options(
            selectinload(StudentStaff.degree).selectinload(Degree.faculty),
            selectinload(StudentStaff.user),
        )
        .order_by(StudentStaff.id_staff.asc())
    )
    if statuses:
        stmt = stmt.where(StudentStaff.staff_status.in_(statuses))

    result = await session.execute(stmt)
    return list(result.scalars().all())

