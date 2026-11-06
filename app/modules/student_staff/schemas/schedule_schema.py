"""Esquemas Pydantic para la gestión de horarios académicos y bloques de clase."""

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
        ...,
        ge=1,
        le=7,
        description="Día de la semana según ISO 8601 (1=Lunes, 7=Domingo)",
    )
    block_start_time: time = Field(..., description="Hora de inicio del bloque")
    block_end_time: time = Field(..., description="Hora de término del bloque")

    @model_validator(mode="after")
    def validate_time_range(self) -> ClassBlockBase:
        """Valida que la hora de término sea posterior a la hora de inicio."""
        if self.block_end_time <= self.block_start_time:
            raise ValueError(
                "La hora de término debe ser posterior a la hora de inicio."
            )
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

    schedule_comments: str | None = Field(
        None, description="Comentarios o notas del horario"
    )
    blocks: list[ClassBlockCreate] = Field(
        ..., description="Lista completa de bloques que reemplazarán los existentes"
    )
