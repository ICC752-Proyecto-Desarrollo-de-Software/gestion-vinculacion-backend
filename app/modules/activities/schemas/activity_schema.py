"""Esquemas de datos Pydantic para el módulo de actividades."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.modules.activities.models.activity_model import ActivityStatus, ActivityType


class ActivityBase(BaseModel):

    """Atributos comunes para la gestión de una actividad de vinculación."""

    title: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Título de la actividad (almacenado en Google Calendar).",
        examples=["Charla Vocacional - Liceo Pablo Neruda"],
    )
    description: str | None = Field(
        default=None,
        description="Descripción detallada de la actividad o notas operativas.",
        examples=["Presentación de carreras de ingeniería para estudiantes de cuarto medio."],
    )
    location: str | None = Field(
        default=None,
        max_length=512,
        description="Ubicación o establecimiento educacional donde se realiza la actividad.",
        examples=["Liceo Pablo Neruda, Temuco"],
    )
    start_datetime: datetime = Field(
        ...,
        description="Fecha y hora de inicio de la actividad (ISO 8601 con zona horaria).",
    )
    end_datetime: datetime = Field(
        ...,
        description="Fecha y hora de término de la actividad (ISO 8601 con zona horaria).",
    )
    activity_type: ActivityType = Field(
        ...,
        description="Tipo de actividad {charla, feria, taller_vocacional, conversatorio, pasantia, otros}.",
    )
    activity_payment: int | None = Field(
        default=None,
        ge=0,
        description="Monto en CLP a pagar al laborante por trabajar en la actividad.",
        examples=[25000],
    )
    attendees: list[EmailStr] = Field(
        default_factory=list,
        description="Lista de correos electrónicos de invitados o laborantes a convocar.",
        examples=[["laborante@ufromail.cl"]],
    )

    @model_validator(mode="after")
    def validate_date_range(self) -> Self:
        """Valida que la fecha y hora de término sea posterior a la de inicio."""
        if self.end_datetime <= self.start_datetime:
            raise ValueError(
                "La fecha/hora de término debe ser estrictamente posterior a la fecha/hora de inicio."
            )
        return self


class ActivityCreate(ActivityBase):
    """Payload de entrada para registrar una nueva actividad."""



class ActivityUpdate(BaseModel):
    """Payload de entrada para la actualización parcial de una actividad."""

    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="Nuevo título de la actividad.",
    )
    description: str | None = Field(
        default=None,
        description="Nueva descripción detallada de la actividad.",
    )
    location: str | None = Field(
        default=None,
        max_length=512,
        description="Nueva ubicación o sede de la actividad.",
    )
    start_datetime: datetime | None = Field(
        default=None,
        description="Nueva fecha y hora de inicio.",
    )
    end_datetime: datetime | None = Field(
        default=None,
        description="Nueva fecha y hora de término.",
    )
    activity_type: ActivityType | None = Field(
        default=None,
        description="Nuevo tipo de actividad.",
    )
    activity_status: ActivityStatus | None = Field(
        default=None,
        description="Nuevo estado de la actividad {programada, finalizada, cancelada}.",
    )
    activity_payment: int | None = Field(
        default=None,
        ge=0,
        description="Nuevo monto a pagar en CLP.",
    )
    attendees: list[EmailStr] | None = Field(
        default=None,
        description="Lista actualizada de correos convocados.",
    )

    @model_validator(mode="after")
    def validate_dates_if_both_provided(self) -> Self:
        """Valida que término sea posterior a inicio si ambas fechas son enviadas."""

        if (
            self.start_datetime is not None
            and self.end_datetime is not None
            and self.end_datetime <= self.start_datetime
        ):
            raise ValueError(
                "La fecha/hora de término debe ser estrictamente posterior a la fecha/hora de inicio."
            )
        return self


class ActivityResponse(BaseModel):
    """Representación unificada híbrida de una actividad combinando PostgreSQL y Calendar."""

    model_config = ConfigDict(from_attributes=True)

    id_activity: str = Field(
        ...,
        description="Identificador único de la actividad (coincide con Google Calendar).",
    )
    title: str = Field(
        ...,
        description="Título de la actividad.",
    )
    description: str | None = Field(
        default=None,
        description="Descripción detallada de la actividad.",
    )
    location: str | None = Field(
        default=None,
        description="Ubicación o establecimiento educacional.",
    )
    start_datetime: datetime = Field(
        ...,
        description="Fecha y hora de inicio.",
    )
    end_datetime: datetime = Field(
        ...,
        description="Fecha y hora de término.",
    )
    activity_type: ActivityType = Field(
        ...,
        description="Tipo de actividad.",
    )
    activity_status: ActivityStatus = Field(
        ...,
        description="Estado actual de la actividad.",
    )
    activity_payment: int | None = Field(
        default=None,
        description="Monto en CLP asignado al laborante.",
    )
    id_coordinator: int = Field(
        ...,
        description="Identificador numérico del coordinador responsable.",
    )
    coordinator_name: str | None = Field(
        default=None,
        description="Nombre completo del coordinador responsable.",
    )
    coordinator_email: str | None = Field(
        default=None,
        description="Correo institucional del coordinador responsable.",
    )
    html_link: str | None = Field(
        default=None,
        description="Enlace directo al evento en Google Calendar web.",
    )
    attendees: list[str] = Field(
        default_factory=list,
        description="Lista de correos electrónicos de los participantes asignados o convocados.",
    )


class ActivityListResponse(BaseModel):
    """Lista estructurada de actividades con total de registros recuperados."""

    items: list[ActivityResponse] = Field(
        default_factory=list,
        description="Listado de actividades encontradas.",
    )
    total_count: int = Field(
        ...,
        description="Cantidad total de actividades en el listado.",
    )
