"""Repositorio de acceso a datos para la disponibilidad y horarios de laborantes."""

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.repositories import auth_repository
from app.modules.student_staff.models.academic_schedule_model import AcademicSchedule
from app.modules.student_staff.models.class_block_model import ClassBlock
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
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


async def get_schedules_by_staff_ids_and_period(
    session: AsyncSession,
    staff_ids: Sequence[int],
    year: int,
    semester: int,
) -> dict[int, AcademicSchedule]:
    """Obtiene en una sola consulta los horarios de varios laborantes para un periodo."""
    if not staff_ids:
        return {}

    stmt = (
        select(AcademicSchedule)
        .options(selectinload(AcademicSchedule.class_blocks))
        .where(
            AcademicSchedule.schedule_id_staff.in_(staff_ids),
            AcademicSchedule.schedule_year == year,
            AcademicSchedule.schedule_semester == semester,
        )
    )
    result = await session.execute(stmt)
    schedules = result.scalars().all()
    return {schedule.schedule_id_staff: schedule for schedule in schedules}


async def save_or_replace_schedule(
    session: AsyncSession,
    staff_id: int,
    year: int,
    semester: int,
    blocks_data: list[ClassBlockCreate],
    comments: str | None = None,
) -> AcademicSchedule:
    """Persiste el horario e implementa la regla de reemplazo idempotente de bloques existentes."""
    schedule = await get_schedule_by_staff_and_period(session, staff_id, year, semester)

    if schedule:
        await session.execute(
            delete(ClassBlock).where(
                ClassBlock.block_id_schedule == schedule.id_schedule
            )
        )
        if comments is not None:
            schedule.schedule_comments = comments
    else:
        schedule = AcademicSchedule(
            schedule_id_staff=staff_id,
            schedule_year=year,
            schedule_semester=semester,
            schedule_comments=comments,
        )
        session.add(schedule)
        await session.flush()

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

    return schedule


async def update_schedule_comments_only(
    session: AsyncSession,
    staff_id: int,
    year: int,
    semester: int,
    comments: str | None,
) -> AcademicSchedule | None:
    """Actualiza únicamente las notas/comentarios de un horario registrado."""
    schedule = await get_schedule_by_staff_and_period(session, staff_id, year, semester)
    if not schedule:
        return None

    schedule.schedule_comments = comments
    return schedule


async def get_staff_members_by_filters(
    session: AsyncSession,
    staff_ids: list[int] | None = None,
    degree_ids: list[int] | None = None,
    faculty_ids: list[int] | None = None,
) -> tuple[Sequence[StudentStaff], list[int]]:
    """Obtiene laborantes aprobados según filtros y lista IDs no encontrados.

    Solo se consideran perfiles con estado `aprobado`; los IDs solicitados que no
    cumplan esa condición se informan como faltantes.
    """
    stmt = (
        select(StudentStaff)
        .options(selectinload(StudentStaff.user))
        .where(StudentStaff.staff_status == StaffStatus.APPROVED)
    )
    filters = []

    if staff_ids:
        filters.append(StudentStaff.id_staff.in_(staff_ids))
    if degree_ids:
        filters.append(StudentStaff.staff_id_degree.in_(degree_ids))
    if faculty_ids:
        stmt = stmt.join(StudentStaff.degree).where(
            Degree.degree_id_faculty.in_(faculty_ids)
        )

    if filters:
        stmt = stmt.where(*filters)

    res = await session.execute(stmt)
    staff_list = res.scalars().all()

    missing_ids: list[int] = []
    if staff_ids:
        found_ids = {s.id_staff for s in staff_list}
        missing_ids = [sid for sid in staff_ids if sid not in found_ids]

    return staff_list, missing_ids
