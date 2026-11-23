from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.core.config import settings
from app.shared.notifications.schemas.notification_schema import (
    ActivityCancelledPayload,
    ActivityInfo,
    ActivityRescheduledPayload,
    CallOpenedPayload,
    NotificationPayload,
    RecipientInfo,
    StaffAssignedPayload,
)

SANTIAGO_TZ = ZoneInfo("America/Santiago")
_WEEKDAYS = [
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
]
_MONTHS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


@dataclass(frozen=True)
class RenderedEmail:
    """Correo ya renderizado: asunto, cuerpo HTML y cuerpo de texto plano."""

    subject: str
    html: str
    text: str


def _to_santiago(value: datetime) -> datetime:
    """Convierte a hora de Santiago; un datetime sin zona se asume en esa zona."""
    if value.tzinfo is None:
        return value.replace(tzinfo=SANTIAGO_TZ)
    return value.astimezone(SANTIAGO_TZ)


def format_date_es(value: datetime) -> str:
    """Formatea la fecha en español, p. ej. "10 de noviembre de 2026"."""
    local = _to_santiago(value)
    return f"{local.day} de {_MONTHS[local.month - 1]} de {local.year}"


def format_datetime_es(value: datetime) -> str:
    """Formatea fecha y hora en español, p. ej. "martes 10 de noviembre de 2026, 09:00"."""
    local = _to_santiago(value)
    weekday = _WEEKDAYS[local.weekday()]
    return f"{weekday} {format_date_es(local)}, {local:%H:%M}"


def format_clp(value: int) -> str:
    """Formatea un monto en pesos chilenos, p. ej. "$30.000"."""
    return f"${value:,}".replace(",", ".")


def sanitize_header(value: str) -> str:
    """Reemplaza saltos de línea por espacios para evitar inyección de cabeceras."""
    return value.replace("\r", " ").replace("\n", " ")


def _format_utc_calendar_date(value: datetime) -> str:
    """Convierte un datetime a cadena UTC en formato YYYYMMDDTHHMMSSZ."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=SANTIAGO_TZ)
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def build_google_calendar_url(activity: ActivityInfo) -> str:
    """Genera la URL directa ("Añadir a Google Calendar") para el evento."""
    start_utc = _format_utc_calendar_date(activity.start_datetime)
    end_utc = _format_utc_calendar_date(activity.end_datetime)
    params: dict[str, str] = {
        "action": "TEMPLATE",
        "text": activity.title,
        "dates": f"{start_utc}/{end_utc}",
    }
    if activity.description:
        params["details"] = activity.description
    if activity.location:
        params["location"] = activity.location
    return f"https://calendar.google.com/calendar/render?{urlencode(params)}"


# Tipo de payload -> (nombre base de la plantilla, función que arma el asunto).
_TEMPLATES: dict[type, tuple[str, Callable[..., str]]] = {
    CallOpenedPayload: (
        "call_opened",
        lambda p: (
            f"Nueva convocatoria: {p.activity.title}"
            f" – {format_date_es(p.activity.start_datetime)}"
        ),
    ),
    StaffAssignedPayload: (
        "staff_assigned",
        lambda p: f"Confirmado: quedaste asignado/a a {p.activity.title}",
    ),
    ActivityCancelledPayload: (
        "activity_cancelled",
        lambda p: (
            f"Actividad cancelada: {p.activity.title}"
            f" ({format_date_es(p.activity.start_datetime)})"
        ),
    ),
    ActivityRescheduledPayload: (
        "activity_rescheduled",
        lambda p: f"Cambio de horario: {p.activity.title}",
    ),
}


class TemplateRenderer:
    """Renderiza los correos de notificación a partir de plantillas Jinja2."""

    def __init__(self, invitations_url: str) -> None:
        self._invitations_url = invitations_url
        self._env = Environment(
            loader=FileSystemLoader(
                Path(__file__).resolve().parent.parent / "templates"
            ),
            autoescape=select_autoescape(
                enabled_extensions=("html.j2",),
                default_for_string=False,
                default=False,
            ),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self._env.filters["datetime_es"] = format_datetime_es
        self._env.filters["date_es"] = format_date_es
        self._env.filters["clp"] = format_clp
        self._env.filters["google_calendar_url"] = build_google_calendar_url
        self._env.globals["google_calendar_url"] = build_google_calendar_url

    def render(
        self, payload: NotificationPayload, recipient: RecipientInfo
    ) -> RenderedEmail:
        """Renderiza el correo del payload para un destinatario.

        Args:
            payload (NotificationPayload): Datos planos de la notificación.
            recipient (RecipientInfo): Destinatario del correo.

        Returns:
            RenderedEmail: Asunto (sin saltos de línea), HTML y texto plano.
        """
        template_name, build_subject = _TEMPLATES[type(payload)]
        context = {
            "payload": payload,
            "activity": payload.activity,
            "recipient": recipient,
            "invitations_url": self._invitations_url,
            "google_calendar_url": build_google_calendar_url(payload.activity),
        }
        return RenderedEmail(
            subject=sanitize_header(build_subject(payload)),
            html=self._env.get_template(f"{template_name}.html.j2").render(context),
            text=self._env.get_template(f"{template_name}.txt.j2").render(context),
        )


@lru_cache
def get_template_renderer() -> TemplateRenderer:
    """Devuelve el renderer compartido, con el enlace a las invitaciones."""
    return TemplateRenderer(f"{settings.FRONTEND_URL.rstrip('/')}/invitaciones")
