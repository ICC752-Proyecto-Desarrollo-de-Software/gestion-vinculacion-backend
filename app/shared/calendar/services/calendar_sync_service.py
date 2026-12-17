"""Servicio de reconciliación incremental de eventos de Google Calendar.

Maneja la recepción de pings de notificación push, consulta los cambios producidos
en Google Calendar de forma no bloqueante y delega la actualización de actividades
al reconciliador inyectado mediante `ActivityReconcilerProtocol`.
"""

import asyncio
from collections.abc import Callable
from typing import Any, Protocol

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.calendar.services.calendar_service import CalendarService


class ActivityReconcilerProtocol(Protocol):
    """Contrato mínimo que debe implementar el reconciliador de actividades."""

    activity_repo: Any

    async def reconcile_single_event(
        self,
        raw_event: dict[str, Any],
        calendar_service: CalendarService,
    ) -> None:
        """Reconcilia un evento crudo recibido en la sincronización incremental."""
        ...

    async def reconcile_event_by_id(
        self,
        event_id: str,
        calendar_service: CalendarService,
    ) -> None:
        """Consulta y reconcilia un evento individual por su identificador."""
        ...


ReconcilerFactory = Callable[
    [AsyncSession, CalendarService], ActivityReconcilerProtocol
]

_reconciler_factory: ReconcilerFactory | None = None


def register_activity_reconciler_factory(factory: ReconcilerFactory) -> None:
    """Registra la fábrica por defecto para instanciar el reconciliador de actividades.

    Permite desacoplar `app/shared/calendar` de `app/modules/activities`, siendo
    configurada desde la capa de composición de la aplicación (`app/api`).

    Args:
        factory (ReconcilerFactory): Función que construye un `ActivityReconcilerProtocol`.
    """
    global _reconciler_factory
    _reconciler_factory = factory


class CalendarSyncService:
    """Servicio orquestador de la sincronización de notificaciones push de Google Calendar."""

    def __init__(
        self,
        db: AsyncSession,
        calendar_service: CalendarService,
        activity_sync_service: ActivityReconcilerProtocol | None = None,
    ) -> None:
        """Inicializa el servicio con sus dependencias.

        Args:
            db (AsyncSession): Sesión activa de base de datos.
            calendar_service (CalendarService): Cliente adaptador de Google Calendar.
            activity_sync_service (ActivityReconcilerProtocol | None): Reconciliador de actividades.

        Raises:
            RuntimeError: Si no se pasó reconciliador ni se registró una fábrica global.
        """
        self.db = db
        self.calendar_service = calendar_service
        if activity_sync_service is not None:
            self.activity_sync_service = activity_sync_service
        elif _reconciler_factory is not None:
            self.activity_sync_service = _reconciler_factory(db, calendar_service)
        else:
            raise RuntimeError(
                "No se ha configurado un reconciliador de actividades para CalendarSyncService."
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
            items, next_token = await asyncio.to_thread(
                self.calendar_service.list_events_incremental,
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
    "ActivityReconcilerProtocol",
    "CalendarSyncService",
    "ReconcilerFactory",
    "register_activity_reconciler_factory",
]
