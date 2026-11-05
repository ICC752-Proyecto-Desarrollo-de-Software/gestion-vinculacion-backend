"""Esquemas Pydantic para la gestión de horarios académicos y disponibilidad de laborantes."""

from datetime import date, datetime, time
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
    def validate_time_range(self) -> "ClassBlockBase":
        """Valida que la hora de término sea posterior a la hora de inicio."""
        if self.block_end_time <= self.block_start_time:
            raise ValueError("La hora de término debe ser posterior a la hora de inicio.")
        return self


class ClassBlockCreate(ClassBlockBase):
    """Esquema de creación para un bloque de clase."""

    pass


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
    """Esquema para la actualización exclusiva de los comentarios del horario (PATCH)."""

    schedule_comments: str = Field(
        ..., max_length=500, description="Comentario o nota sobre la disponibilidad del periodo"
    )


class AvailabilityCheckRequest(BaseModel):
    """Solicitud para verificar la disponibilidad de laborantes para un rango de fecha y hora."""

    start_datetime: datetime = Field(
        ..., description="Fecha y hora de inicio de la actividad proyectada"
    )
    end_datetime: datetime = Field(
        ..., description="Fecha y hora de término de la actividad proyectada"
    )
    staff_ids: list[int] | None = Field(
        None, description="Lista explícita de IDs de laborantes a consultar (opcional)"
    )
    degree_id: int | None = Field(
        None, description="Filtrar disponibilidad por ID de carrera (opcional)"
    )
    faculty_id: int | None = Field(
        None, description="Filtrar disponibilidad por ID de facultad (opcional)"
    )
    year: int | None = Field(
        None, ge=2000, le=2100, description="Año académico (opcional, derivado si se omite)"
    )
    semester: int | None = Field(
        None, ge=1, le=2, description="Semestre académico 1 o 2 (opcional, derivado si se omite)"
    )

    @model_validator(mode="after")
    def validate_datetimes(self) -> "AvailabilityCheckRequest":
        """Valida que la fecha de término sea posterior a la de inicio."""
        if self.end_datetime <= self.start_datetime:
            raise ValueError("La fecha y hora de término debe ser posterior a la de inicio.")
        return self


class OverlappingBlockInfo(BaseModel):
    """Información de un bloque de clase que genera tope de horario."""

    subject_code: str = Field(..., description="Código de la asignatura")
    subject_name: str = Field(..., description="Nombre de la asignatura")
    block_start_time: time = Field(..., description="Hora de inicio de la clase")
    block_end_time: time = Field(..., description="Hora de término de la clase")


class StaffAvailabilityResult(BaseModel):
    """Resultado individual de disponibilidad para un laborante."""

    id_staff: int = Field(..., description="ID del laborante")
    staff_name: str = Field(..., description="Nombre completo del laborante")
    staff_email: str = Field(..., description="Correo institucional del laborante")
    busy: bool = Field(
        ..., description="True si tiene tope de horario con clases, False si está disponible"
    )
    overlapping_blocks: list[OverlappingBlockInfo] = Field(
        default_factory=list, description="Lista de clases que topan en el horario"
    )


class AvailabilityCheckResponse(BaseModel):
    """Respuesta completa del chequeo de disponibilidad en lote."""

    check_date: date = Field(..., description="Fecha evaluada")
    start_time: time = Field(..., description="Hora inicio consultada")
    end_time: time = Field(..., description="Hora término consultada")
    year: int = Field(..., description="Año académico evaluado")
    semester: int = Field(..., description="Semestre académico evaluado")
    results: list[StaffAvailabilityResult] = Field(
        default_factory=list, description="Estado de disponibilidad por laborante"
    )
    missing_staff_ids: list[int] = Field(
        default_factory=list, description="IDs de laborantes solicitados que no fueron encontrados"
    )
