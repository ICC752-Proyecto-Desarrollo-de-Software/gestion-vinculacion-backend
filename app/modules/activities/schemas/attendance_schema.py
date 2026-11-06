"""Esquemas de datos Pydantic para la gestión de asistencia y horas trabajadas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AttendanceItemUpdate(BaseModel):
    """Elemento unitario para la actualización de asistencia de un laborante."""

    model_config = ConfigDict(from_attributes=True)

    id_staff: int = Field(
        ...,
        description="Identificador del laborante asignado a la actividad.",
        examples=[1],
    )
    attended: bool | None = Field(
        default=None,
        description="Estado de asistencia: True si asistió, False si no asistió o se bajó, None para reiniciar a pendiente.",
        examples=[True],
    )


# Alias por compatibilidad con el plan de especificación técnica
AttendanceUpdateItemSchema = AttendanceItemUpdate


class ActivityAttendanceBatchUpdateRequest(BaseModel):
    """Cuerpo de petición para actualización por lote de asistencia de laborantes."""

    model_config = ConfigDict(from_attributes=True)

    items: list[AttendanceItemUpdate] = Field(
        ...,
        min_length=1,
        description="Lista de registros de asistencia a actualizar (al menos 1 elemento).",
    )


class AttendanceRecordResponse(BaseModel):
    """Representación del registro de asistencia y cómputo de horas de un laborante."""

    model_config = ConfigDict(from_attributes=True)

    id_staff: int = Field(
        ...,
        description="Identificador del laborante.",
        examples=[1],
    )
    staff_name: str = Field(
        ...,
        description="Nombre completo o nombre del laborante.",
        examples=["Juan Pérez"],
    )
    staff_lastname: str | None = Field(
        default=None,
        description="Apellido(s) del laborante.",
        examples=["Pérez"],
    )
    staff_email: str = Field(
        ...,
        description="Correo electrónico institucional del laborante.",
        examples=["j.perez01@ufromail.cl"],
    )
    staff_rut: str | None = Field(
        default=None,
        description="RUT del laborante en formato estándar.",
        examples=["12345678-9"],
    )
    attended: bool | None = Field(
        default=None,
        description="Estado de asistencia registrado (None: pendiente, True: asistió, False: ausente).",
        examples=[True],
    )
    attendance_at: datetime | None = Field(
        default=None,
        description="Marca de tiempo UTC en que se registró o actualizó la asistencia.",
    )
    hours_worked: float = Field(
        default=0.0,
        description="Horas trabajadas calculadas dinámicamente según la duración de la actividad.",
        examples=[3.5],
    )
    worked_hours: float | None = Field(
        default=None,
        description="Alias de hours_worked para compatibilidad con interfaces dependientes.",
        examples=[3.5],
    )

    def model_post_init(self, context: Any, /) -> None:
        """Sincroniza hours_worked y worked_hours para garantizar consistencia."""
        if self.worked_hours is None:
            self.worked_hours = self.hours_worked
        elif self.hours_worked == 0.0 and self.worked_hours != 0.0:
            self.hours_worked = self.worked_hours


# Alias por compatibilidad con el plan de especificación técnica
StaffAttendanceItemResponse = AttendanceRecordResponse


class ActivityAttendanceListResponse(BaseModel):
    """Respuesta consolidada de asistencia y métricas de una actividad."""

    model_config = ConfigDict(from_attributes=True)

    id_activity: str = Field(
        ...,
        description="Identificador único de la actividad.",
        examples=["cal-evt-12345"],
    )
    total_assigned: int = Field(
        ...,
        description="Total de laborantes formalmente asignados a la actividad.",
        examples=[4],
    )
    total_attended: int = Field(
        ...,
        description="Total de laborantes que asistieron a la actividad (attended=True).",
        examples=[3],
    )
    activity_duration_hours: float = Field(
        ...,
        description="Duración en horas calculada dinámicamente a partir de las fechas de inicio y término.",
        examples=[3.5],
    )
    staff: list[AttendanceRecordResponse] = Field(
        default_factory=list,
        description="Listado de laborantes asignados con su estado de asistencia y horas.",
    )
    items: list[AttendanceRecordResponse] = Field(
        default_factory=list,
        description="Alias de lista de laborantes asignados.",
    )

    def model_post_init(self, context: Any, /) -> None:
        """Garantiza paridad entre campos staff e items."""
        if not self.items and self.staff:
            self.items = list(self.staff)
        elif not self.staff and self.items:
            self.staff = list(self.items)

    @property
    def attendances(self) -> list[AttendanceRecordResponse]:
        """Propiedad de conveniencia alineada con la terminología de asistencia."""
        return self.staff


# Alias por compatibilidad con el plan de especificación técnica
ActivityAttendanceResponse = ActivityAttendanceListResponse


class ActivityAttendanceBatchUpdateResponse(BaseModel):
    """Respuesta tras procesar una actualización en lote de asistencia."""

    model_config = ConfigDict(from_attributes=True)

    updated_count: int = Field(
        ...,
        description="Cantidad de registros de asistencia actualizados exitosamente en la transacción.",
        examples=[2],
    )
    items: list[AttendanceRecordResponse] = Field(
        default_factory=list,
        description="Registros de asistencia correspondientes a la actualización procesada.",
    )
    id_activity: str | None = Field(
        default=None,
        description="Identificador de la actividad procesada.",
    )
    total_assigned: int | None = Field(
        default=None,
        description="Total de laborantes asignados.",
    )
    total_attended: int | None = Field(
        default=None,
        description="Total de laborantes con asistencia confirmada.",
    )
    activity_duration_hours: float | None = Field(
        default=None,
        description="Duración en horas calculada de la actividad.",
    )
    staff: list[AttendanceRecordResponse] = Field(
        default_factory=list,
        description="Lista completa de laborantes con su estado actualizado.",
    )

    def model_post_init(self, context: Any, /) -> None:
        """Garantiza consistencia si solo se entrega items o staff."""
        if not self.staff and self.items:
            self.staff = list(self.items)
