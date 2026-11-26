"""Servicio de consulta de actividades para otros módulos de negocio."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.activities.repositories.activity_repository import (
    ActivityRepository,
)

if TYPE_CHECKING:
    from app.modules.activities.models.activity_model import Activity


class ActivityLookupService:
    """Consulta datos de actividades sin exponer repositorios entre módulos."""

    def __init__(self, session: AsyncSession) -> None:
        """Inicializa el servicio con la sesión activa de base de datos."""
        self.repository = ActivityRepository(session)

    async def get_activity_windows_by_ids(
        self, activity_ids: Sequence[str]
    ) -> dict[str, Activity]:
        """Obtiene actividades por identificadores delegando en el repositorio."""
        if not activity_ids:
            return {}

        activities = await self.repository.get_by_ids(activity_ids)
        return {activity.id_activity: activity for activity in activities}
