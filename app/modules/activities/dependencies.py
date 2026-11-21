"""Factorías de inyección de dependencias para el módulo de actividades."""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_activity_recipients_provider
from app.core.database.session import get_db
from app.modules.activities.services.activity_service import (
    ActivityRecipientsProvider,
    ActivityService,
)
from app.modules.activities.services.attendance_service import AttendanceService
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)
from app.shared.notifications.services.notification_service import (
    NotificationService,
    get_notification_service,
)


def get_activity_service(
    db: AsyncSession = Depends(get_db),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
    recipients_provider: ActivityRecipientsProvider = Depends(
        get_activity_recipients_provider
    ),
) -> ActivityService:
    """Construye una instancia de ActivityService con sus dependencias inyectadas.

    Args:
        db (AsyncSession): Sesión activa de base de datos.
        calendar_service (CalendarService): Cliente adaptador de Google Calendar.
        notification_service (NotificationService): Servicio para envío de notificaciones.
        recipients_provider (ActivityRecipientsProvider): Proveedor de destinatarios.

    Returns:
        ActivityService: Instancia configurada del servicio de actividades.
    """
    return ActivityService(
        db=db,
        calendar_service=calendar_service,
        notification_service=notification_service,
        recipients_provider=recipients_provider,
    )


def get_attendance_service(
    db: AsyncSession = Depends(get_db),
) -> AttendanceService:
    """Construye una instancia de AttendanceService con la sesión de base de datos inyectada.

    Args:
        db (AsyncSession): Sesión activa de base de datos.

    Returns:
        AttendanceService: Instancia configurada del servicio de asistencia.
    """
    return AttendanceService(db=db)
