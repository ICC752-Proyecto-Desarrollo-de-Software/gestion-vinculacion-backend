"""Esquemas Pydantic para la gestión de horarios académicos y disponibilidad de laborantes."""

from datetime import datetime, time
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ClassBlockBase(BaseModel):
    """Campos base de un bloque de clase ocupado."""

    block_subject_name: str = Field(
        ..., max_length=100, description="Nombre de la asignatura"
    )
    block_subject_code: str = Field(
        ..., max_length=10, description="Código de la asignatura"
    )
    block_weekday: int = Field(
        ..., ge=1, le=7, description="Día de la semana según ISO 8601 (1=Lunes, 7=Domingo)"
    )
    block_start_time: time = Field(..., description="Hora de inicio del bloque")
    block_end_time: time = Field(..., description="Hora de término del bloque")

    @model_validator(mode="after")
    def validate_time_range(self) -> ClassBlockBase:
        """Valida que la hora de término sea posterior a la hora de inicio."""
        if self.block_end_time <= self.block_start_time:
            raise ValueError("La hora de término debe ser posterior a la hora de inicio.")
        return self


class ClassBlockCreate(ClassBlockBase):
    """Esquema de creación para un bloque de clase."""


class ClassBlockResponse(ClassBlockBase):
    """Esquema de respuesta para un bloque de clase registrado."""

    model_config = ConfigDict(from_attributes=True)

    id_block: int = Field(..., description="Identificador único del bloque")
    block_id_schedule: int = Field(..., description="ID del horario académico asociado")


class AcademicScheduleResponse(BaseModel):
    """Respuesta con el horario académico completo del laborante y sus bloques."""

    model_config = ConfigDict(from_attributes=True)

    id_schedule: int = Field(..., description="ID único del horario")
    schedule_id_staff: int = Field(..., description="ID del laborante asociado")
    schedule_semester: int = Field(..., description="Semestre académico (1 o 2)")
    schedule_year: int = Field(..., description="Año académico (ej: 2026)")
    schedule_uploaded_at: datetime = Field(..., description="Fecha y hora de carga")
    schedule_comments: str | None = Field(None, description="Comentarios adicionales")
    class_blocks: list[ClassBlockResponse] = Field(
        default_factory=list, description="Lista de bloques de clase ocupados"
    )


class ScheduleUpdate(BaseModel):
    """Esquema para la actualización manual de bloques del horario (PUT)."""

    schedule_comments: str | None = Field(None, description="Comentarios o notas del horario")
    blocks: list[ClassBlockCreate] = Field(
        ..., description="Lista completa de bloques que reemplazarán los existentes"
    )


class ScheduleCommentUpdate(BaseModel):
    """Esquema para crear/modificar únicamente el comentario del horario (PATCH)."""

    schedule_comments: str | None = Field(
        ..., description="Comentario o nota para el horario del periodo"
    )


class AvailabilityCheckRequest(BaseModel):
    """Petición para consultar disponibilidad masiva de laborantes en un rango de fecha/hora."""

    start_datetime: datetime = Field(..., description="Fecha y hora de inicio de la actividad")
    end_datetime: datetime = Field(..., description="Fecha y hora de término de la actividad")
    staff_ids: list[int] | None = Field(
        None, description="Lista opcional de IDs de laborantes a consultar"
    )
    degree_id: int | None = Field(
        None, description="ID de carrera opcional para filtrar laborantes"
    )
    faculty_id: int | None = Field(
        None, description="ID de facultad opcional para filtrar laborantes"
    )
    year: int | None = Field(
        None, description="Año académico (se deduce de start_datetime si es None)"
    )
    semester: int | None = Field(
        None, description="Semestre académico 1 o 2 (se deduce de start_datetime si es None)"
    )

    @model_validator(mode="after")
    def validate_datetimes(self) -> AvailabilityCheckRequest:
        """Valida que la fecha de término sea posterior a la de inicio."""
        if self.end_datetime <= self.start_datetime:
            raise ValueError("La fecha de término debe ser posterior a la fecha de inicio.")
        return self


class OverlappingBlockInfo(BaseModel):
    """Detalle de un bloque de clase que choca con el horario consultado."""

    block_subject_name: str = Field(..., description="Nombre del ramo")
    block_subject_code: str = Field(..., description="Código del ramo")
    block_weekday: int = Field(..., description="Día de la semana (1-7)")
    block_start_time: time = Field(..., description="Hora inicio clase")
    block_end_time: time = Field(..., description="Hora fin clase")


class StaffAvailabilityResult(BaseModel):
    """Resultado de disponibilidad para un laborante en particular."""

    staff_id: int = Field(..., description="ID del laborante")
    user_name: str = Field(..., description="Nombre del laborante")
    user_lastname: str = Field(..., description="Apellido del laborante")
    user_email: str = Field(..., description="Correo del laborante")
    busy: bool = Field(..., description="True si tiene tope de horario con sus clases")
    overlapping_blocks: list[OverlappingBlockInfo] = Field(
        default_factory=list, description="Lista de bloques de clase que colisionan"
    )


class PeriodInfo(BaseModel):
    """Información del periodo académico consultado."""

    year: int = Field(..., description="Año académico")
    semester: int = Field(..., description="Semestre académico")


class AvailabilityCheckResponse(BaseModel):
    """Respuesta completa del chequeo de disponibilidad horaria."""

    checked_period: PeriodInfo = Field(..., description="Periodo evaluado")
    results: list[StaffAvailabilityResult] = Field(
        default_factory=list, description="Disponibilidad de los laborantes evaluados"
    )
    missing_staff_ids: list[int] = Field(
        default_factory=list, description="IDs de laborantes solicitados no encontrados"
    )
