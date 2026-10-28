"""Repositorio de acceso a datos para la entidad Activity en PostgreSQL.

Encapsula todas las operaciones de consulta y persistencia en la tabla `activities`
mediante SQLAlchemy asíncrono, aislando la capa de servicios de los detalles de base de datos.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.models.coordinator_model import Coordinator
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)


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

    async def list_activities(
        self,
        time_min: datetime | None = None,
        time_max: datetime | None = None,
        activity_type: ActivityType | None = None,
        activity_status: ActivityStatus | None = None,
        id_coordinator: int | None = None,
    ) -> list[Activity]:
        """Consulta actividades con filtros opcionales de fechas, tipo, estado y coordinador.

        Args:
            time_min (datetime | None): Fecha y hora mínima de inicio.
            time_max (datetime | None): Fecha y hora máxima de término.
            activity_type (ActivityType | None): Tipo de actividad a filtrar.
            activity_status (ActivityStatus | None): Estado de la actividad a filtrar.
            id_coordinator (int | None): ID del coordinador responsable a filtrar.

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
            stmt = stmt.where(Activity.activity_status == activity_status)
        if id_coordinator is not None:
            stmt = stmt.where(Activity.activity_id_coordinator == id_coordinator)

        stmt = stmt.order_by(Activity.activity_start_datetime.asc())
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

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
