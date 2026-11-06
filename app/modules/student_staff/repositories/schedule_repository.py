"""Repositorio de acceso a datos para la disponibilidad y horarios de laborantes."""

from collections.abc import Sequence
from datetime import time

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.repositories import auth_repository
from app.modules.student_staff.models.academic_schedule_model import AcademicSchedule
from app.modules.student_staff.models.class_block_model import ClassBlock
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.student_staff_model import StudentStaff
from app.modules.student_staff.schemas.schedule_schema import ClassBlockCreate


async def get_student_staff_by_email(
    session: AsyncSession, email: str
) -> StudentStaff | None:
    """Busca el perfil de laborante correspondiente al correo electrónico autenticado."""
    db_user = await auth_repository.get_user_by_email(session, email)
    if not db_user:
        return None

    stmt = select(StudentStaff).where(StudentStaff.staff_id_user == db_user.id_user)
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_student_staff_by_id(
    session: AsyncSession, staff_id: int
) -> StudentStaff | None:
    """Obtiene un laborante por su ID precargando la relación de usuario."""
    stmt = (
        select(StudentStaff)
        .options(selectinload(StudentStaff.user))
        .where(StudentStaff.id_staff == staff_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_schedule_by_staff_and_period(
    session: AsyncSession, staff_id: int, year: int, semester: int
) -> AcademicSchedule | None:
    """Obtiene el horario de un laborante para un año y semestre precargando sus bloques."""
    stmt = (
        select(AcademicSchedule)
        .options(selectinload(AcademicSchedule.class_blocks))
        .where(
            AcademicSchedule.schedule_id_staff == staff_id,
            AcademicSchedule.schedule_year == year,
            AcademicSchedule.schedule_semester == semester,
        )
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def save_or_replace_schedule(
    session: AsyncSession,
    staff_id: int,
    year: int,
    semester: int,
    blocks_data: list[ClassBlockCreate],
    comments: str | None = None,
) -> AcademicSchedule:
    """Persiste el horario e implementa la regla de reemplazo idempotente de bloques existentes."""
    # 1. Buscar si ya existe un registro de horario para el semestre/año
    schedule = await get_schedule_by_staff_and_period(session, staff_id, year, semester)

    if schedule:
        # Reemplazo idempotente: Eliminar bloques anteriores
        await session.execute(
            delete(ClassBlock).where(ClassBlock.block_id_schedule == schedule.id_schedule)
        )
        if comments is not None:
            schedule.schedule_comments = comments
    else:
        # Crear nuevo registro de horario
        schedule = AcademicSchedule(
            schedule_id_staff=staff_id,
            schedule_year=year,
            schedule_semester=semester,
            schedule_comments=comments,
        )
        session.add(schedule)
        await session.flush()  # Obtener id_schedule asignado por la BD

    # 2. Insertar los nuevos bloques
    new_blocks = [
        ClassBlock(
            block_id_schedule=schedule.id_schedule,
            block_subject_name=b.block_subject_name,
            block_subject_code=b.block_subject_code,
            block_weekday=b.block_weekday,
            block_start_time=b.block_start_time,
            block_end_time=b.block_end_time,
        )
        for b in blocks_data
    ]
    session.add_all(new_blocks)

    await session.commit()
    # Recargar con la relación actualizada
    res = await get_schedule_by_staff_and_period(session, staff_id, year, semester)
    assert res is not None
    return res


async def update_schedule_comment(
    session: AsyncSession,
    staff_id: int,
    year: int,
    semester: int,
    comments: str | None,
) -> AcademicSchedule | None:
    """Actualiza o elimina el comentario de un horario existente."""
    schedule = await get_schedule_by_staff_and_period(session, staff_id, year, semester)
    if not schedule:
        return None

    schedule.schedule_comments = comments
    await session.commit()
    return await get_schedule_by_staff_and_period(session, staff_id, year, semester)


async def get_staff_members_by_filters(
    session: AsyncSession,
    staff_ids: list[int] | None = None,
    degree_id: int | None = None,
    faculty_id: int | None = None,
) -> Sequence[StudentStaff]:
    """Obtiene una lista de laborantes según filtros opcionales de IDs, carrera o facultad."""
    stmt = select(StudentStaff).options(selectinload(StudentStaff.user))

    if staff_ids:
        stmt = stmt.where(StudentStaff.id_staff.in_(staff_ids))

    if degree_id:
        stmt = stmt.where(StudentStaff.staff_id_degree == degree_id)

    if faculty_id:
        stmt = stmt.join(Degree).where(Degree.degree_id_faculty == faculty_id)

    result = await session.execute(stmt)
    return result.scalars().all()
