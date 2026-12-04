"""Dependencias de FastAPI que ensamblan módulos de negocio entre sí."""

from collections.abc import Awaitable, Callable

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.session import get_db
from app.shared.notifications.schemas.notification_schema import RecipientInfo


async def get_activity_recipients_provider(
    db: AsyncSession = Depends(get_db),
) -> Callable[[str], Awaitable[list[RecipientInfo]]]:
    """Entrega la función que lista los laborantes de una actividad.

    Returns:
        Callable[[str], Awaitable[list[RecipientInfo]]]: Función que recibe el id
            de la actividad y devuelve sus destinatarios.
    """
    # Importación diferida para evitar un ciclo: application_call -> su
    # repositorio -> app.modules.activities -> router de activities ->
    # app.api.dependencies -> application_call (aún a medio cargar).
    from app.modules.application_call.services.application_call_service import (
        ApplicationCallService,
    )

    return ApplicationCallService(db).list_activity_recipients


async def get_activity_lookup_service(
    db: AsyncSession = Depends(get_db),
) -> object:
    """Entrega el servicio de consulta de actividades para otros módulos."""
    from app.modules.activities.services.activity_lookup_service import (
        ActivityLookupService,
    )

    return ActivityLookupService(db)


async def get_schedule_service(
    db: AsyncSession = Depends(get_db),
) -> object:
    """Entrega el servicio de disponibilidad horaria de los laborantes."""
    from app.modules.student_staff.services.schedule_service import ScheduleService

    return ScheduleService(db)


def configure_calendar_reconciler() -> None:
    """Registra la fábrica de ActivitySyncService para desacoplar shared/calendar."""
    from app.shared.calendar.services.calendar_sync_service import (
        ActivityReconcilerProtocol,
        register_activity_reconciler_factory,
    )

    def _build_reconciler(
        db: AsyncSession,
        calendar_service: object,
    ) -> ActivityReconcilerProtocol:
        from app.modules.activities.services.activity_sync_service import (
            ActivitySyncService,
        )

        return ActivitySyncService(db, calendar_service)  # type: ignore[arg-type]

    register_activity_reconciler_factory(_build_reconciler)
