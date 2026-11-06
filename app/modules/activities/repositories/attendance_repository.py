"""Repositorio de acceso a datos para asistencia y participación de laborantes en PostgreSQL.

Encapsula operaciones sobre `Activity` y `ActivityStaff` vinculadas a la asistencia,
manteniendo aislada la capa de servicios de los detalles de SQLAlchemy.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.auth.models.user_model import User  # noqa: F401
from app.modules.activities.models.activity_model import Activity
from app.modules.activities.schemas.attendance_schema import AttendanceItemUpdate
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.student_staff.models.student_staff_model import StudentStaff


async def get_activity_by_id(
    session: AsyncSession, activity_id: str
) -> Activity | None:
    """Recupera una actividad por su clave primaria.

    Args:
        session (AsyncSession): Sesión activa de base de datos.
        activity_id (str): Identificador único de la actividad.

    Returns:
        Activity | None: La entidad encontrada o None si no existe.
    """
    stmt = select(Activity).where(Activity.id_activity == activity_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_activity_staff_list(
    session: AsyncSession, activity_id: str
) -> list[ActivityStaff]:
    """Consulta la lista de laborantes asignados a una actividad con datos personales.

    Carga de forma relacional mediante joinedload StudentStaff y User.

    Args:
        session (AsyncSession): Sesión activa de base de datos.
        activity_id (str): Identificador de la actividad.

    Returns:
        list[ActivityStaff]: Lista de participaciones ordenadas por id_staff ascendente.
    """
    stmt = (
        select(ActivityStaff)
        .where(ActivityStaff.act_staff_id_activity == activity_id)
        .options(joinedload(ActivityStaff.student_staff).joinedload(StudentStaff.user))
        .order_by(ActivityStaff.act_staff_id_staff.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().unique().all())


def apply_attendance_updates(
    records: list[ActivityStaff],
    updates: list[AttendanceItemUpdate] | list[dict[str, Any]],
) -> list[ActivityStaff]:
    """Aplica en memoria de la sesión los registros de asistencia en ActivityStaff.

    Para cada elemento, actualiza `act_staff_attended` y asigna `act_staff_attendance_at`
    con la marca de tiempo UTC actual (o None si attended es None). No ejecuta commit.

    Args:
        records (list[ActivityStaff]): Lista de participaciones cargadas en la sesión.
        updates (list[AttendanceItemUpdate] | list[dict[str, Any]]): Elementos a actualizar.

    Returns:
        list[ActivityStaff]: Lista de registros actualizados.
    """
    staff_map = {rec.act_staff_id_staff: rec for rec in records}
    now_utc = datetime.now(UTC)
    updated_records: list[ActivityStaff] = []

    for item in updates:
        id_staff = item.id_staff if hasattr(item, "id_staff") else item["id_staff"]
        attended = item.attended if hasattr(item, "attended") else item.get("attended")

        if id_staff in staff_map:
            rec = staff_map[id_staff]
            rec.act_staff_attended = attended
            rec.act_staff_attendance_at = now_utc if attended is not None else None
            updated_records.append(rec)

    return updated_records


async def update_staff_attendance_batch(
    session: AsyncSession,
    activity_id: str,
    updates: list[AttendanceItemUpdate] | list[dict[str, Any]],
    records: list[ActivityStaff] | None = None,
) -> list[ActivityStaff]:
    """Actualiza en memoria de la sesión los registros de asistencia en ActivityStaff.

    Si no se proporcionan `records`, se consultan desde la base de datos para `activity_id`.
    Aplica las modificaciones llamando a `apply_attendance_updates`. No ejecuta commit.

    Args:
        session (AsyncSession): Sesión activa de base de datos.
        activity_id (str): Identificador de la actividad.
        updates (list[AttendanceItemUpdate] | list[dict[str, Any]]): Elementos a actualizar.
        records (list[ActivityStaff] | None, optional): Lista de participaciones precargadas. Defaults to None.

    Returns:
        list[ActivityStaff]: Lista de registros actualizados.
    """
    if records is None:
        records = await get_activity_staff_list(session, activity_id)
    return apply_attendance_updates(records, updates)


class AttendanceRepository:
    """Manejador orientado a objetos de operaciones de persistencia de asistencia."""

    def __init__(self, session: AsyncSession) -> None:
        """Inicializa el repositorio con la sesión de SQLAlchemy.

        Args:
            session (AsyncSession): Sesión asíncrona de base de datos.
        """
        self.session = session

    async def get_activity_by_id(self, activity_id: str) -> Activity | None:
        """Obtiene una actividad por su identificador."""
        return await get_activity_by_id(self.session, activity_id)

    async def get_activity_staff_list(self, activity_id: str) -> list[ActivityStaff]:
        """Obtiene la lista de laborantes asignados a la actividad."""
        return await get_activity_staff_list(self.session, activity_id)

    def apply_attendance_updates(
        self,
        records: list[ActivityStaff],
        updates: list[AttendanceItemUpdate] | list[dict[str, Any]],
    ) -> list[ActivityStaff]:
        """Aplica las modificaciones de asistencia sobre los registros provistos."""
        return apply_attendance_updates(records, updates)

    async def update_staff_attendance_batch(
        self,
        activity_id: str,
        updates: list[AttendanceItemUpdate] | list[dict[str, Any]],
        records: list[ActivityStaff] | None = None,
    ) -> list[ActivityStaff]:
        """Actualiza el estado de asistencia de los laborantes en lote."""
        return await update_staff_attendance_batch(
            self.session, activity_id, updates, records=records
        )
