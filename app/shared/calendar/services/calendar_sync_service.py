"""Servicio de reconciliación incremental de eventos de Google Calendar hacia PostgreSQL.

Maneja la recepción de pings de notificación push, consulta los cambios producidos
en Google Calendar y delega la actualización de la tabla `activities` a ActivitySyncService.
Re-exporta las funciones de conciliación para preservar total compatibilidad con tests y llamadas existentes.
"""

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.activities.services.activity_sync_service import (
    ActivitySyncService,
    _handle_cancelled_event,
    _handle_existing_event_update,
    _handle_new_external_event,
    parse_event_datetime,
    reconcile_event_by_id,
    reconcile_single_event,
    resolve_coordinator_by_email,
)
from app.shared.calendar.services.calendar_service import (
    CalendarService,
)


class CalendarSyncService:
    """Servicio orquestador de la sincronización de notificaciones push de Google Calendar."""

    def __init__(
        self,
        db: AsyncSession,
        calendar_service: CalendarService,
        activity_sync_service: ActivitySyncService | None = None,
    ) -> None:
        """Inicializa el servicio con sus dependencias.

        Args:
            db (AsyncSession): Sesión activa de base de datos.
            calendar_service (CalendarService): Cliente adaptador de Google Calendar.
            activity_sync_service (ActivitySyncService | None): Servicio de conciliación de actividades.
        """
        self.db = db
        self.calendar_service = calendar_service
        self.activity_sync_service = activity_sync_service or ActivitySyncService(
            db, calendar_service
        )
        self.activity_repo = self.activity_sync_service.activity_repo

    async def process_notification(self, sync_token: str | None = None) -> str | None:
        """Procesa una notificación de cambio consultando y reconciliando eventos modificados.

        Args:
            sync_token (str | None): Token previo de sincronización incremental.

        Returns:
            str | None: Nuevo token de sincronización `nextSyncToken` para futuras llamadas.
        """
        try:
            items, next_token = self.calendar_service.list_events_incremental(
                sync_token=sync_token,
                show_deleted=True,
            )
            logger.info(
                f"Reconciliando {len(items)} eventos modificados desde Google Calendar."
            )

            for event in items:
                await self.activity_sync_service.reconcile_single_event(
                    event, self.calendar_service
                )

            return next_token
        except Exception as exc:
            logger.error(f"Fallo durante la reconciliación de Google Calendar: {exc}")
            raise

    async def reconcile_event_by_id(self, event_id: str) -> None:
        """Verifica y reconcilia un evento individual consultando su estado a Google Calendar.

        Args:
            event_id (str): Identificador único del evento en Google Calendar.
        """
        await self.activity_sync_service.reconcile_event_by_id(
            event_id, self.calendar_service
        )


__all__ = [
    "ActivitySyncService",
    "CalendarSyncService",
    "_handle_cancelled_event",
    "_handle_existing_event_update",
    "_handle_new_external_event",
    "parse_event_datetime",
    "reconcile_event_by_id",
    "reconcile_single_event",
    "resolve_coordinator_by_email",
]
