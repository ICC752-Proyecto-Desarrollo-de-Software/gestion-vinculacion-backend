"""Esquemas Pydantic para el módulo de disponibilidad horaria de laborantes."""

from datetime import datetime, time
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.shared.time_utils import ensure_santiago


class ClassBlockBase(BaseModel):
    """Esquema base para un bloque de clase."""

    model_config = ConfigDict(from_attributes=True)

    block_subject_name: str = Field(
        ..., max_length=100, description="Nombre de la asignatura"
    )
    block_subject_code: str = Field(
        ..., max_length=10, description="Código de la asignatura"
    )
    block_weekday: int = Field(
        ..., ge=1, le=7, description="Día de la semana (1: Lunes, 7: Domingo)"
    )
    block_start_time: time = Field(..., description="Hora de inicio")
    block_end_time: time = Field(..., description="Hora de término")

    @model_validator(mode="after")
    def validate_time_range(self) -> Self:
        """Valida que la hora de término sea posterior a la de inicio."""
        if self.block_end_time <= self.block_start_time:
            raise ValueError(
                "La hora de término del bloque debe ser posterior a la de inicio."
            )
        return self


class ClassBlockCreate(ClassBlockBase):
    """Esquema para la creación de un bloque de clase."""


class ClassBlockResponse(ClassBlockBase):
    """Esquema de respuesta para un bloque de clase."""

    id_block: int
    block_id_schedule: int


class AcademicScheduleResponse(BaseModel):
    """Esquema de respuesta del horario académico completo."""

    model_config = ConfigDict(from_attributes=True)

    id_schedule: int
    schedule_id_staff: int
    schedule_semester: int
    schedule_year: int
    schedule_uploaded_at: datetime
    schedule_comments: str | None = None
    class_blocks: list[ClassBlockResponse] = Field(default_factory=list)


class ScheduleUpdate(BaseModel):
    """Esquema para la actualización manual del horario."""

    schedule_comments: str | None = None
    blocks: list[ClassBlockCreate] = Field(default_factory=list)


class CommentUpdate(BaseModel):
    """Esquema para la actualización parcial del comentario del horario."""

    schedule_comments: str | None = Field(
        None, description="Comentario o nota sobre la disponibilidad"
    )


class AvailabilityCheckRequest(BaseModel):
    """Esquema para la solicitud de verificación masiva de disponibilidad."""

    start_datetime: datetime = Field(
        ..., description="Fecha y hora de inicio de la actividad"
    )
    end_datetime: datetime = Field(
        ..., description="Fecha y hora de término de la actividad"
    )
    staff_ids: list[int] | None = Field(
        None, description="Filtro opcional por IDs de laborantes"
    )
    degree_ids: list[int] | None = Field(
        None, description="Filtro opcional por IDs de carrera"
    )
    faculty_ids: list[int] | None = Field(
        None, description="Filtro opcional por IDs de facultad"
    )
    year: int | None = Field(
        None,
        ge=2000,
        le=2100,
        description="Año académico opcional (por defecto año de start_datetime)",
    )
    semester: int | None = Field(
        None,
        ge=1,
        le=2,
        description="Semestre académico opcional (por defecto según fecha)",
    )

    @model_validator(mode="after")
    def validate_datetime_range(self) -> Self:
        """Valida el rango y normaliza las fechas a la zona horaria de Santiago."""
        start = ensure_santiago(self.start_datetime)
        end = ensure_santiago(self.end_datetime)
        if end <= start:
            raise ValueError(
                "La fecha y hora de término debe ser posterior a la de inicio."
            )
        self.start_datetime = start
        self.end_datetime = end
        return self


class AvailabilityRangeItem(BaseModel):
    """Rango de fechas identificado para la verificación masiva."""

    range_id: str = Field(
        ..., min_length=1, description="Identificador del rango evaluado"
    )
    start_datetime: datetime = Field(
        ..., description="Fecha y hora de inicio del rango"
    )
    end_datetime: datetime = Field(..., description="Fecha y hora de término del rango")

    @model_validator(mode="after")
    def validate_datetime_range(self) -> Self:
        """Valida el rango y normaliza las fechas a la zona horaria de Santiago."""
        start = ensure_santiago(self.start_datetime)
        end = ensure_santiago(self.end_datetime)
        if end <= start:
            raise ValueError(
                "La fecha y hora de término debe ser posterior a la de inicio."
            )
        self.start_datetime = start
        self.end_datetime = end
        return self


class AvailabilityRangesCheckRequest(BaseModel):
    """Solicitud de disponibilidad para varios rangos y un mismo conjunto de laborantes."""

    staff_ids: list[int] = Field(
        ..., min_length=1, description="IDs de los laborantes a evaluar"
    )
    year: int | None = Field(
        None,
        ge=2000,
        le=2100,
        description="Año académico opcional (por defecto según el primer rango)",
    )
    semester: int | None = Field(
        None,
        ge=1,
        le=2,
        description="Semestre académico opcional (por defecto según el primer rango)",
    )
    ranges: list[AvailabilityRangeItem] = Field(
        ..., min_length=1, description="Rangos de fecha a evaluar"
    )

    @model_validator(mode="after")
    def validate_unique_range_ids(self) -> Self:
        """Valida que no se repitan identificadores de rango."""
        range_ids = [item.range_id for item in self.ranges]
        if len(range_ids) != len(set(range_ids)):
            raise ValueError("Los identificadores de rango deben ser únicos.")
        return self


class OverlappingBlockInfo(BaseModel):
    """Información del bloque que genera traslape."""

    model_config = ConfigDict(from_attributes=True)

    block_subject_name: str
    block_subject_code: str
    block_weekday: int
    block_start_time: time
    block_end_time: time


class StaffAvailabilityResult(BaseModel):
    """Resultado de disponibilidad para un laborante en la verificación masiva."""

    id_staff: int
    staff_name: str | None = None
    staff_email: str | None = None
    has_schedule: bool = Field(
        True,
        description="False si el laborante no tiene un horario registrado para el periodo",
    )
    is_busy: bool = Field(
        ..., description="True si presenta al menos un traslape en el rango solicitado"
    )
    overlapping_blocks: list[OverlappingBlockInfo] = Field(default_factory=list)


class AvailabilityCheckResponse(BaseModel):
    """Respuesta de la verificación masiva de disponibilidad."""

    start_datetime: datetime
    end_datetime: datetime
    year: int
    semester: int
    results: list[StaffAvailabilityResult] = Field(default_factory=list)
    missing_staff_ids: list[int] = Field(default_factory=list)


class AvailabilityRangesCheckResponse(BaseModel):
    """Respuesta de la verificación de disponibilidad por rangos."""

    year: int
    semester: int
    results: dict[str, list[StaffAvailabilityResult]] = Field(default_factory=dict)
    missing_staff_ids: list[int] = Field(default_factory=list)
