"""Esquemas Pydantic para el módulo de disponibilidad horaria de laborantes."""

from datetime import datetime, time

from pydantic import BaseModel, ConfigDict, Field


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
        None, description="Año académico opcional (por defecto año de start_datetime)"
    )
    semester: int | None = Field(
        None, description="Semestre académico opcional (por defecto según fecha)"
    )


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
