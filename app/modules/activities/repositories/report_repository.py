"""Repositorio de acceso a datos para la reportería y liquidación mensual de pagos."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.auth.models.user_model import User  # noqa: F401
from app.modules.activities.models.activity_model import Activity
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.student_staff.models.degree_model import Degree  # noqa: F401
from app.modules.student_staff.models.student_staff_model import StudentStaff


async def get_monthly_attended_staff(
    session: AsyncSession,
    start_datetime: datetime,
    end_datetime: datetime,
) -> list[ActivityStaff]:
    """Obtiene todas las participaciones con asistencia confirmada dentro de un rango temporal.

    Carga de forma anticipada las relaciones con la actividad asociada, el laborante,
    su usuario base y su carrera universitaria.

    Args:
        session (AsyncSession): Sesión activa de base de datos.
        start_datetime (datetime): Límite inferior del rango (inclusivo).
        end_datetime (datetime): Límite superior del rango (inclusivo).

    Returns:
        list[ActivityStaff]: Lista de participaciones con relaciones cargadas.
    """
    stmt = (
        select(ActivityStaff)
        .join(ActivityStaff.activity)
        .join(ActivityStaff.student_staff)
        .options(
            joinedload(ActivityStaff.activity),
            joinedload(ActivityStaff.student_staff).joinedload(StudentStaff.user),
            joinedload(ActivityStaff.student_staff).joinedload(StudentStaff.degree),
        )
        .where(
            ActivityStaff.act_staff_attended.is_(True),
            Activity.activity_start_datetime >= start_datetime,
            Activity.activity_start_datetime <= end_datetime,
        )
        .order_by(
            StudentStaff.staff_enrollment_number.asc(),
            Activity.activity_start_datetime.asc(),
        )
    )
    result = await session.execute(stmt)
    return list(result.scalars().unique().all())
