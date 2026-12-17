from email.message import EmailMessage
from email.utils import formataddr

from fastapi import BackgroundTasks, Depends
from loguru import logger

from app.core.config import settings
from app.shared.notifications.schemas.notification_schema import (
    ActivityCancelledPayload,
    ActivityInvitationPayload,
    ActivityRescheduledPayload,
    CallOpenedPayload,
    NotificationPayload,
    RecipientInfo,
    StaffAssignedPayload,
)
from app.shared.notifications.services.email_sender_service import (
    EmailSender,
    get_email_sender,
)
from app.shared.notifications.services.template_renderer_service import (
    TemplateRenderer,
    get_template_renderer,
)


class NotificationService:
    """Arma los correos y los encola para enviarlos en segundo plano."""

    def __init__(
        self,
        background_tasks: BackgroundTasks,
        sender: EmailSender,
        renderer: TemplateRenderer | None = None,
    ) -> None:
        self._background_tasks = background_tasks
        self._sender = sender
        self._renderer = renderer or get_template_renderer()

    def notify_call_opened(
        self, recipients: list[RecipientInfo], payload: CallOpenedPayload
    ) -> None:
        """Notifica la apertura de una convocatoria."""
        self._enqueue(recipients, payload)

    def notify_staff_assigned(
        self, recipients: list[RecipientInfo], payload: StaffAssignedPayload
    ) -> None:
        """Notifica la asignación de un laborante a una actividad."""
        self._enqueue(recipients, payload)

    def notify_activity_invitation(
        self, recipients: list[RecipientInfo], payload: ActivityInvitationPayload
    ) -> None:
        """Notifica a los laborantes invitados directamente a una actividad."""
        self._enqueue(recipients, payload)

    def notify_activity_cancelled(
        self, recipients: list[RecipientInfo], payload: ActivityCancelledPayload
    ) -> None:
        """Notifica la cancelación de una actividad."""
        self._enqueue(recipients, payload)

    def notify_activity_rescheduled(
        self, recipients: list[RecipientInfo], payload: ActivityRescheduledPayload
    ) -> None:
        """Notifica la reprogramación de una actividad."""
        self._enqueue(recipients, payload)

    def _enqueue(
        self, recipients: list[RecipientInfo], payload: NotificationPayload
    ) -> None:
        """Renderiza un correo por destinatario y encola una única tarea de envío.

        Descarta destinatarios sin correo o repetidos (sin distinguir mayúsculas).
        Nunca lanza: un fallo se registra y se continúa.
        """
        try:
            seen: set[str] = set()
            messages: list[EmailMessage] = []
            for recipient in recipients:
                key = recipient.email.strip().lower()
                if not key or key in seen:
                    continue
                seen.add(key)
                try:
                    messages.append(self._build_message(payload, recipient))
                except Exception:  # noqa: BLE001  # Un destinatario inválido no debe afectar a los demás
                    logger.exception(
                        "No se pudo armar el correo para {}", recipient.email
                    )
                    continue
            if messages:
                self._background_tasks.add_task(self._send_safely, messages)
        except Exception:  # noqa: BLE001  # Notificar nunca debe romper la operación de negocio
            logger.exception("No se pudo preparar la notificación por correo")

    def _build_message(
        self, payload: NotificationPayload, recipient: RecipientInfo
    ) -> EmailMessage:
        rendered = self._renderer.render(payload, recipient)
        message = EmailMessage()
        message["Subject"] = rendered.subject
        if settings.SMTP_USER:
            message["From"] = formataddr((settings.MAIL_FROM_NAME, settings.SMTP_USER))
        message["To"] = formataddr((recipient.name, recipient.email))
        if payload.activity.coordinator_email:
            message["Reply-To"] = payload.activity.coordinator_email
        message.set_content(rendered.text)
        message.add_alternative(rendered.html, subtype="html")
        if isinstance(payload, StaffAssignedPayload):
            self._attach_calendar_invitation(message, payload, recipient)
        return message

    def _attach_calendar_invitation(
        self,
        message: EmailMessage,
        payload: StaffAssignedPayload,
        recipient: RecipientInfo,
    ) -> None:
        """Adjunta la invitación RFC 5545 si es posible, sin bloquear ante excepciones."""
        try:
            from app.shared.calendar.services.ical_service import ICalendarService

            coord_email = (payload.activity.coordinator_email or "").strip() or None
            coord_name = (payload.activity.coordinator_name or "").strip() or None
            smtp_user = (settings.SMTP_USER or "").strip() or None
            organizer_email = coord_email or smtp_user
            organizer_name = coord_name or (
                (settings.MAIL_FROM_NAME or "").strip() or None
                if not coord_email and smtp_user
                else None
            )

            ics_bytes = ICalendarService.build_event_ics(
                activity_id=payload.activity.activity_id,
                title=payload.activity.title,
                start_datetime=payload.activity.start_datetime,
                end_datetime=payload.activity.end_datetime,
                description=payload.activity.description,
                location=payload.activity.location,
                coordinator_name=organizer_name,
                coordinator_email=organizer_email,
                staff_name=recipient.name,
                staff_email=recipient.email,
                method="PUBLISH",
                sequence=payload.activity.sequence,
            )
            message.add_attachment(
                ics_bytes,
                maintype="text",
                subtype="calendar",
                filename="invitacion.ics",
                disposition="inline",
                params={
                    "method": "PUBLISH",
                    "name": "invitacion.ics",
                    "charset": "UTF-8",
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "No se pudo generar o adjuntar la invitación iCalendar para {}: {}",
                recipient.email,
                exc,
            )

    async def _send_safely(self, messages: list[EmailMessage]) -> None:
        """Envía el lote; cualquier error se registra y no se propaga."""
        try:
            await self._sender.send(messages)
        except Exception:  # noqa: BLE001  # Un fallo de correo nunca debe propagarse
            logger.exception("Falló el envío de notificaciones por correo")


def get_notification_service(
    background_tasks: BackgroundTasks,
    sender: EmailSender = Depends(get_email_sender),
) -> NotificationService:
    """Dependencia de FastAPI que construye el servicio de notificaciones."""
    return NotificationService(background_tasks, sender)
