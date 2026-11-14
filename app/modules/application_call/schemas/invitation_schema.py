"""Esquemas Pydantic para invitaciones directas a actividades."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.activities.models.activity_model import ActivityStatus, ActivityType
from app.modules.application_call.models.activity_invitation_model import (
    InvitationStatus,
)


class InvitationCreateRequest(BaseModel):
    """Datos para crear o reenviar invitaciones directas a una actividad."""

    activity_id: str = Field(
        ...,
        max_length=1024,
        description=(
            "Identificador de la actividad a la que se invita (id de Google "
            "Calendar, columna activities.id_activity de tipo String(1024))."
        ),
        examples=["abc123def456ghi789"],
    )
    staff_ids: list[int] = Field(
        ...,
        min_length=1,
        description=(
            "Identificadores de los laborantes a invitar. Si ya tienen una "
            "invitación pendiente o rechazada, se reutiliza la misma fila."
        ),
        examples=[[10, 12]],
    )


class InvitationRespondRequest(BaseModel):
    """Respuesta del laborante a una invitación directa."""

    status: Literal["aceptada", "rechazada"] = Field(
        ...,
        description="Respuesta del laborante a la invitación.",
        examples=["aceptada"],
    )


class InvitationActivityResponse(BaseModel):
    """Datos de la actividad incluidos en una invitación."""

    model_config = ConfigDict(from_attributes=True)

    activity_id: str = Field(
        ...,
        description="Identificador de la actividad invitada.",
    )
    activity_type: ActivityType = Field(
        ...,
        description="Tipo de actividad.",
    )
    activity_status: ActivityStatus = Field(
        ...,
        description="Estado actual de la actividad.",
    )
    activity_start_datetime: datetime = Field(
        ...,
        description="Fecha y hora de inicio de la actividad.",
    )
    activity_end_datetime: datetime = Field(
        ...,
        description="Fecha y hora de término de la actividad.",
    )
    activity_hourly_payment: int | None = Field(
        default=None,
        ge=0,
        description="Valor en CLP por hora de trabajo asignado al laborante.",
    )


class InvitationResponse(BaseModel):
    """Invitación directa con los datos de la actividad y del laborante."""

    id_invitation: int = Field(
        ...,
        description="Identificador de la invitación.",
    )
    activity_id: str = Field(
        ...,
        description="Identificador de la actividad invitada.",
    )
    staff_id: int = Field(
        ...,
        description="Identificador del laborante invitado.",
    )
    status: InvitationStatus = Field(
        ...,
        description="Estado actual de la invitación.",
    )
    sent_at: datetime = Field(
        ...,
        description="Fecha y hora del último envío o reenvío de la invitación.",
    )
    responded_at: datetime | None = Field(
        default=None,
        description="Fecha y hora de la respuesta; nula mientras está pendiente.",
    )
    activity: InvitationActivityResponse = Field(
        ...,
        description="Datos de la actividad invitada.",
    )
    staff_name: str | None = Field(
        default=None,
        description="Nombre completo del laborante invitado.",
    )
    staff_email: str | None = Field(
        default=None,
        description="Correo del laborante invitado.",
    )
    degree_name: str | None = Field(
        default=None,
        description="Carrera del laborante invitado.",
    )
