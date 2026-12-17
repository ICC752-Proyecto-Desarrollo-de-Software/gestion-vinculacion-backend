"""Repositorio de acceso a datos para la entidad Activity en PostgreSQL.

Encapsula todas las operaciones de consulta y persistencia en la tabla `activities`
mediante SQLAlchemy asíncrono, aislando la capa de servicios de los detalles de base de datos.
"""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.models.coordinator_model import Coordinator
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.shared.time_utils import SANTIAGO_TZ, ensure_santiago


class ActivityRepository:
    """Maneja las operaciones de persistencia y consulta para las actividades."""

    def __init__(self, db: AsyncSession) -> None:
        """Inicializa el repositorio con la sesión asíncrona de base de datos.

        Args:
            db (AsyncSession): Sesión activa de SQLAlchemy.
        """
        self.db = db

    async def get_by_id(self, id_activity: str) -> Activity | None:
        """Busca una actividad por su clave primaria, cargando relaciones de coordinador.

        Args:
            id_activity (str): Identificador único de la actividad.

        Returns:
            Activity | None: La entidad encontrada o None si no existe.
        """
        stmt = (
            select(Activity)
            .options(selectinload(Activity.coordinator).selectinload(Coordinator.user))
            .where(Activity.id_activity == id_activity)
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_ids(self, ids: Sequence[str]) -> list[Activity]:
        """Busca actividades por identificadores en una sola consulta.

        Args:
            ids (Sequence[str]): Identificadores de actividades a buscar.

        Returns:
            list[Activity]: Actividades encontradas (vacío si `ids` está vacío).
        """
        if not ids:
            return []

        stmt = select(Activity).where(Activity.id_activity.in_(set(ids)))
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    def _build_status_clause(status: ActivityStatus, ref_now: datetime):
        """Construye la cláusula WHERE de SQLAlchemy para el filtro semántico de estado.

        Args:
            status (ActivityStatus): Estado deseado para el filtro.
            ref_now (datetime): Marca de tiempo de referencia en zona horaria Santiago.

        Returns:
            BinaryExpression | ColumnElement[bool]: Expresión booleana de SQLAlchemy.
        """
        if status == ActivityStatus.FINISHED:
            return or_(
                Activity.activity_status == ActivityStatus.FINISHED,
                and_(
                    Activity.activity_status != ActivityStatus.CANCELLED,
                    Activity.activity_end_datetime <= ref_now,
                ),
            )
        if status == ActivityStatus.SCHEDULED:
            return and_(
                Activity.activity_status == ActivityStatus.SCHEDULED,
                Activity.activity_end_datetime > ref_now,
            )
        if status == ActivityStatus.CANCELLED:
            return Activity.activity_status == ActivityStatus.CANCELLED
        return Activity.activity_status == status

    async def list_activities(
        self,
        time_min: datetime | None = None,
        time_max: datetime | None = None,
        activity_type: ActivityType | None = None,
        activity_status: ActivityStatus | None = None,
        id_coordinator: int | None = None,
        now: datetime | None = None,
    ) -> list[Activity]:
        """Consulta actividades con filtros opcionales de fechas, tipo, estado y coordinador.

        Aplica consulta inteligente de estado: actividades programadas cuya fecha de término
        haya expirado son inferidas como 'finalizada', mientras que el filtro 'programada'
        excluye aquellas cuyo término ya ocurrió.

        Args:
            time_min (datetime | None): Fecha y hora mínima de inicio.
            time_max (datetime | None): Fecha y hora máxima de término.
            activity_type (ActivityType | None): Tipo de actividad a filtrar.
            activity_status (ActivityStatus | None): Estado de la actividad a filtrar.
            id_coordinator (int | None): ID del coordinador responsable a filtrar.
            now (datetime | None): Marca temporal de referencia (por defecto hora actual en Santiago).

        Returns:
            list[Activity]: Lista de actividades que cumplen los filtros, ordenadas por inicio asc.
        """
        stmt = select(Activity).options(
            selectinload(Activity.coordinator).selectinload(Coordinator.user)
        )

        if time_min is not None:
            stmt = stmt.where(Activity.activity_start_datetime >= time_min)
        if time_max is not None:
            stmt = stmt.where(Activity.activity_end_datetime <= time_max)
        if activity_type is not None:
            stmt = stmt.where(Activity.activity_type == activity_type)
        if activity_status is not None:
            ref_now = (
                ensure_santiago(now) if now is not None else datetime.now(SANTIAGO_TZ)
            )
            stmt = stmt.where(self._build_status_clause(activity_status, ref_now))
        else:
            stmt = stmt.where(Activity.activity_status != ActivityStatus.CANCELLED)
        if id_coordinator is not None:
            stmt = stmt.where(Activity.activity_id_coordinator == id_coordinator)

        stmt = stmt.order_by(Activity.activity_start_datetime.asc())
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def update_expired_activities_status(
        self, now: datetime | None = None
    ) -> int:
        """Actualiza masivamente a 'finalizada' todas las actividades vencidas con estado 'programada'.

        Args:
            now (datetime | None): Marca de tiempo de corte. Si es None, usa datetime.now(SANTIAGO_TZ).

        Returns:
            int: Número de actividades cuyo estado fue modificado.
        """
        ref_now = ensure_santiago(now) if now is not None else datetime.now(SANTIAGO_TZ)

        stmt = (
            update(Activity)
            .where(
                and_(
                    Activity.activity_status == ActivityStatus.SCHEDULED,
                    Activity.activity_end_datetime <= ref_now,
                )
            )
            .values(activity_status=ActivityStatus.FINISHED)
        )
        result = await self.db.execute(stmt)
        await self.db.commit()
        return int(result.rowcount or 0)

    async def create(self, activity: Activity) -> Activity:
        """Persiste una nueva fila de actividad en la base de datos.

        Args:
            activity (Activity): Instancia del modelo Activity a insertar.

        Returns:
            Activity: Instancia persistida y refrescada.
        """
        self.db.add(activity)
        await self.db.commit()
        await self.db.refresh(activity)
        return activity

    async def update(self, activity: Activity) -> Activity:
        """Confirma los cambios realizados en una entidad Activity existente.

        Args:
            activity (Activity): Instancia modificada a persistir.

        Returns:
            Activity: Instancia actualizada y refrescada.
        """
        await self.db.commit()
        await self.db.refresh(activity)
        return activity

    async def update_status(
        self, activity: Activity, new_status: ActivityStatus
    ) -> Activity:
        """Actualiza el estado operativo de una actividad en la base de datos.

        Args:
            activity (Activity): Instancia de la actividad a modificar.
            new_status (ActivityStatus): Nuevo estado de la actividad.

        Returns:
            Activity: Instancia actualizada con su nuevo estado.
        """
        activity.activity_status = new_status
        await self.db.commit()
        await self.db.refresh(activity)
        return activity

    async def update_activities_status_batch(
        self, activity_ids: list[str], new_status: ActivityStatus
    ) -> int:
        """Actualiza masivamente el estado de múltiples actividades en una sola transacción.

        Args:
            activity_ids (list[str]): Lista de identificadores de actividades a modificar.
            new_status (ActivityStatus): Nuevo estado operativo a asignar.

        Returns:
            int: Número de actividades cuyo estado fue actualizado.
        """
        if not activity_ids:
            return 0
        stmt = (
            update(Activity)
            .where(Activity.id_activity.in_(activity_ids))
            .values(activity_status=new_status)
        )
        result = await self.db.execute(stmt)
        await self.db.commit()
        return int(result.rowcount or 0)
