"""Esquemas de datos Pydantic para el servicio compartido de Google Calendar API.
Define los contratos de entrada y salida para eventos de actividades programadas.
"""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.shared.time_utils import ensure_santiago


class CalendarEventBase(BaseModel):
    """Esquema base que contiene los atributos principales de un evento de calendario."""

    summary: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Título o resumen del evento de la actividad.",
        examples=["Taller Vocacional - Liceo Pablo Neruda"],
    )
    description: str | None = Field(
        default=None,
        description="Descripción detallada de la actividad, tipo o notas operativas.",
        examples=[
            "Taller vocacional presencial para cuartos medios. Llevar folletería."
        ],
    )
    location: str | None = Field(
        default=None,
        description="Ubicación o establecimiento educacional donde se realiza la actividad.",
        examples=["Liceo Pablo Neruda, Temuco"],
    )
    start_time: datetime = Field(
        ...,
        description="Fecha y hora de inicio de la actividad (ISO 8601 con zona horaria).",
    )
    end_time: datetime = Field(
        ...,
        description="Fecha y hora de término de la actividad (ISO 8601 con zona horaria).",
    )
    attendees: list[EmailStr] = Field(
        default_factory=list,
        description="Lista de correos electrónicos de los participantes o laborantes asignados.",
        examples=[["laborante1@ufromail.cl", "coordinador@ufrontera.cl"]],
    )
    time_zone: str = Field(
        default="America/Santiago",
        description="Zona horaria del evento.",
    )


class CalendarEventCreate(CalendarEventBase):
    """Esquema para la creación de un nuevo evento en Google Calendar."""

    @model_validator(mode="after")
    def validate_date_range(self) -> Self:
        """Valida que la fecha y hora de término sea estrictamente posterior a la de inicio."""
        start = ensure_santiago(self.start_time)
        end = ensure_santiago(self.end_time)
        if end <= start:
            raise ValueError(
                "La fecha/hora de término debe ser estrictamente posterior a la fecha/hora de inicio."
            )
        return self


class CalendarEventUpdate(BaseModel):
    """Esquema para la actualización parcial de un evento existente en Google Calendar."""

    summary: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="Nuevo título del evento.",
    )
    description: str | None = Field(
        default=None,
        description="Nueva descripción de la actividad.",
    )
    location: str | None = Field(
        default=None,
        description="Nueva ubicación de la actividad.",
    )
    start_time: datetime | None = Field(
        default=None,
        description="Nueva fecha y hora de inicio.",
    )
    end_time: datetime | None = Field(
        default=None,
        description="Nueva fecha y hora de término.",
    )
    attendees: list[EmailStr] | None = Field(
        default=None,
        description="Lista actualizada de participantes.",
    )
    time_zone: str | None = Field(
        default=None,
        description="Zona horaria del evento.",
    )

    @model_validator(mode="after")
    def validate_date_range_if_both_present(self) -> Self:
        """Valida coherencia temporal si se especifican tanto inicio como término."""
        if self.start_time is not None and self.end_time is not None:
            start = ensure_santiago(self.start_time)
            end = ensure_santiago(self.end_time)
            if end <= start:
                raise ValueError(
                    "La fecha/hora de término debe ser estrictamente posterior a la fecha/hora de inicio."
                )
        return self


class CalendarEventResponse(CalendarEventBase):
    """Esquema de respuesta que representa un evento registrado en Google Calendar."""

    id: str = Field(
        ...,
        description="Identificador único del evento asignado por Google Calendar.",
    )
    html_link: str | None = Field(
        default=None,
        description="Enlace directo para visualizar o editar el evento en Google Calendar web.",
    )
    status: str | None = Field(
        default="confirmed",
        description="Estado del evento en Google Calendar (confirmed, tentative, cancelled).",
    )
    created_at: datetime | None = Field(
        default=None,
        description="Fecha de creación del evento en Google Calendar.",
    )
    updated_at: datetime | None = Field(
        default=None,
        description="Fecha de última actualización del evento en Google Calendar.",
    )

    model_config = ConfigDict(from_attributes=True)


class CalendarEventListResponse(BaseModel):
    """Esquema de respuesta para listas paginadas o colecciones de eventos de calendario."""

    items: list[CalendarEventResponse] = Field(
        default_factory=list,
        description="Colección de eventos obtenidos de Google Calendar.",
    )
    total_count: int = Field(
        ...,
        description="Cantidad total de eventos devueltos.",
    )


class CalendarWatchResponse(BaseModel):
    """Respuesta tras iniciar la suscripción a notificaciones push de Google Calendar."""

    channel_id: str = Field(
        ...,
        description="Identificador único del canal de notificación registrado.",
    )
    resource_id: str = Field(
        ...,
        description="Identificador del recurso observado por Google Calendar.",
    )
    expiration: str | None = Field(
        default=None,
        description="Timestamp de expiración del canal asignado por Google.",
    )


class CalendarStopWatchRequest(BaseModel):
    """Payload para cancelar una suscripción activa a notificaciones push."""

    channel_id: str = Field(
        ...,
        description="ID del canal a cancelar.",
    )
    resource_id: str = Field(
        ...,
        description="Resource ID devuelto al registrar el canal.",
    )
