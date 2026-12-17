import html
import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

_LINE_BREAK_TAGS = re.compile(r"<br\s*/?>|</p\s*>", re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")


def clean_description(value: str | None) -> str:
    """Convierte la descripción a texto plano y elimina la lista de participantes.

    Se pasa a texto plano antes de cortar el marcador para cubrir el caso en que
    Google Calendar lo envuelva en etiquetas HTML.

    Args:
        value (str | None): Descripción original, posiblemente con HTML.

    Returns:
        str: Texto plano sin el bloque "Participantes convocados".
    """
    # Importación diferida: `app/shared/calendar/__init__.py` importa su router, que
    # importa `calendar_sync_service`, que importa `app.modules.activities`, cuyo
    # servicio importa `shared/notifications`. Al inicio del archivo provocaría
    # "partially initialized module".
    from app.shared.calendar.services.calendar_service import ATTENDEES_NOTE_PREFIX

    if not value:
        return ""
    text = _LINE_BREAK_TAGS.sub("\n", value)
    text = html.unescape(_TAGS.sub("", text)).replace("\xa0", " ")
    text = text.split(ATTENDEES_NOTE_PREFIX, 1)[0]
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(lines).strip("\n")


class RecipientInfo(BaseModel):
    """Destinatario de una notificación."""

    name: str
    email: str


class ActivityInfo(BaseModel):
    """Datos planos de la actividad que se incluyen en los correos."""

    title: str
    activity_id: str | None = None
    description: str = ""
    location: str = ""
    activity_type: str
    start_datetime: datetime
    end_datetime: datetime
    hourly_payment: int | None = None
    coordinator_name: str | None = None
    coordinator_email: str | None = None
    sequence: int = Field(default=0, ge=0)

    @field_validator("description", mode="before")
    @classmethod
    def _clean_description(cls, value: str | None) -> str:
        return clean_description(value)

    @field_validator("location", mode="before")
    @classmethod
    def _default_location(cls, value: str | None) -> str:
        return "" if value is None else value


class CallOpenedPayload(BaseModel):
    """Convocatoria abierta; lista vacía de carreras significa todas."""

    activity: ActivityInfo
    degree_names: list[str]


class StaffAssignedPayload(BaseModel):
    """Laborante asignado a una actividad."""

    activity: ActivityInfo
    via_call: bool


class ActivityInvitationPayload(BaseModel):
    """Invitación directa de un coordinador a una actividad (pendiente de respuesta)."""

    activity: ActivityInfo


class ActivityCancelledPayload(BaseModel):
    """Actividad cancelada."""

    activity: ActivityInfo


class ActivityRescheduledPayload(BaseModel):
    """Actividad reprogramada."""

    activity: ActivityInfo
    previous_start: datetime
    previous_end: datetime


NotificationPayload = (
    CallOpenedPayload
    | StaffAssignedPayload
    | ActivityInvitationPayload
    | ActivityCancelledPayload
    | ActivityRescheduledPayload
)
