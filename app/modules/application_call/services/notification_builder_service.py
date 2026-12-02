"""Constructores puros compartidos por los servicios del módulo application_call.

Arman los datos planos (destinatarios y ficha de la actividad) que consume
`app.shared.notifications`, de modo que `ApplicationCallService` e
`InvitationService` reutilicen una única implementación.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from loguru import logger

from app.shared.notifications.schemas.notification_schema import (
    ActivityInfo,
    RecipientInfo,
)

if TYPE_CHECKING:
    from app.modules.activities.models.activity_model import Activity
    from app.modules.student_staff.models.student_staff_model import StudentStaff
    from app.shared.calendar.services.calendar_service import CalendarService


def recipient_from_staff(staff: StudentStaff) -> RecipientInfo | None:
    """Convierte un laborante en destinatario de correo.

    Returns:
        RecipientInfo | None: None si el laborante no tiene usuario o correo.
    """
    user = staff.user
    if user is None or not user.user_email:
        return None
    name = f"{user.user_name} {user.user_lastname}".strip()
    return RecipientInfo(name=name, email=user.user_email)


def build_activity_info(
    activity: Activity, calendar_service: CalendarService | None
) -> ActivityInfo:
    """Arma los datos planos de la actividad para los correos.

    Lee título, descripción y lugar desde Google Calendar; si falla o no hay
    servicio de Calendar, usa un título genérico y deja el resto vacío.
    """
    title = f"Actividad ({activity.activity_type.value})"
    description = ""
    location = ""
    if calendar_service is not None:
        try:
            event = calendar_service.get_event(activity.id_activity)
            title = event.summary or title
            description = event.description or ""
            location = event.location or ""
        except Exception as exc:  # noqa: BLE001  # Cualquier fallo de Calendar (DNS, token) usa el respaldo; el correo se envía igual
            logger.warning(
                "No se pudo leer Calendar para notificar la actividad {}: {}",
                activity.id_activity,
                exc,
            )
    coordinator_user = (
        activity.coordinator.user if getattr(activity, "coordinator", None) else None
    )
    coordinator_name = None
    coordinator_email = None
    if coordinator_user is not None:
        name_val = getattr(coordinator_user, "user_name", None)
        last_val = getattr(coordinator_user, "user_lastname", None)
        if isinstance(name_val, str) and isinstance(last_val, str):
            coordinator_name = f"{name_val} {last_val}".strip()
        email_val = getattr(coordinator_user, "user_email", None)
        if isinstance(email_val, str):
            coordinator_email = email_val
    return ActivityInfo(
        title=title,
        activity_id=activity.id_activity,
        description=description,
        location=location,
        activity_type=activity.activity_type.value,
        start_datetime=activity.activity_start_datetime,
        end_datetime=activity.activity_end_datetime,
        hourly_payment=activity.activity_hourly_payment,
        coordinator_name=coordinator_name,
        coordinator_email=coordinator_email,
    )
