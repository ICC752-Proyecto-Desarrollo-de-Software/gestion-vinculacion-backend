"""Servicio de consulta de actividades para otros módulos de negocio."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.activities.models.activity_model import Activity


class ActivityLookupService:
    """Consulta datos de actividades sin exponer repositorios entre módulos."""

    def __init__(self, session: AsyncSession) -> None:
        """Inicializa el servicio con la sesión activa de base de datos."""
        self.session = session

    async def get_activity_windows_by_ids(
        self, activity_ids: Sequence[str]
    ) -> dict[str, Activity]:
        """Obtiene actividades por identificadores en una sola consulta."""
        if not activity_ids:
            return {}

        stmt = select(Activity).where(Activity.id_activity.in_(set(activity_ids)))
        result = await self.session.execute(stmt)
        activities = result.scalars().all()
        return {activity.id_activity: activity for activity in activities}
