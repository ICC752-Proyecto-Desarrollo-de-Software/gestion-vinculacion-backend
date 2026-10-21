"""Esquemas Pydantic para el módulo application_call (convocatorias).

Modela el flujo de convocatorias dirigidas según el modelo de la v4 del PDF:
1. El coordinador abre una convocatoria (application_call) para una actividad
   filtrando por facultades/carreras (relación 1:1 con la actividad).
2. El backend invita a los laborantes que calzan con el filtro
   (application_attend queda pendiente: sin fecha de confirmación).
3. Cada laborante confirma su disponibilidad (application_attend.attend_date).
4. El coordinador acepta a los laborantes confirmados (application_attend.approved),
   que quedan registrados en activity_staff con su asistencia.
"""

from datetime import datetime

from pydantic import BaseModel, Field


class ApplicationCallCreate(BaseModel):
    """Datos para abrir una convocatoria (application_call) sobre una actividad."""

    activity_id: int = Field(
        ...,
        description="Identificador de la actividad a la que pertenece la convocatoria.",
    )
    faculty_filter: list[int] | None = Field(
        default=None,
        description=(
            "Lista de identificadores de facultades cuyos laborantes pueden "
            "participar. 'null' significa que todas las facultades pueden participar."
        ),
    )
    degree_filter: list[int] | None = Field(
        default=None,
        description=(
            "Lista de identificadores de carreras cuyos laborantes pueden "
            "participar. 'null' significa que todas las carreras pueden participar."
        ),
    )
    invited_staff_ids: list[int] = Field(
        ...,
        description=(
            "Lista de identificadores de laborantes invitados. "
            "TEMPORAL en la maqueta: en la implementación final el backend "
            "deriva esta lista automáticamente desde los filtros de "
            "facultad/carrera contra la tabla student_staff."
        ),
    )


class AttendCounts(BaseModel):
    """Conteo de asistentes (application_attend) por estado dentro de una convocatoria."""

    pendiente: int = Field(
        0,
        description="Invitados que aún no confirman su disponibilidad.",
    )
    confirmado: int = Field(
        0,
        description=(
            "Invitados que confirmaron asistencia (attend_date) pero aún no "
            "son aceptados por el coordinador (approved = false)."
        ),
    )
    aprobado: int = Field(
        0,
        description="Invitados aceptados por el coordinador (approved = true).",
    )


class ApplicationCallResponse(BaseModel):
    """Respuesta con los datos de una convocatoria (application_call) y sus estadísticas."""

    id_application: int
    activity_id: int
    faculty_filter: list[int] | None = None
    degree_filter: list[int] | None = None
    created_at: datetime
    attend_counts: AttendCounts


class ApplicationCallAssignRequest(BaseModel):
    """DTO de API (no es una tabla del PDF) con los laborantes que el coordinador elige aceptar."""

    staff_ids: list[int] = Field(
        ...,
        description="Identificadores de los laborantes confirmados a aceptar en la convocatoria.",
        examples=[[1, 3]],
    )


class ApplicationCallAssignResponse(BaseModel):
    """Resultado de la aceptación de laborantes confirmados a la actividad."""

    id_application: int
    assigned_staff_ids: list[int] = Field(
        ...,
        description=(
            "Identificadores de los laborantes aceptados por el coordinador "
            "(application_attend.approved = true)."
        ),
    )


class ApplicationAttendResponse(BaseModel):
    """Respuesta con el estado de un asistente (application_attend) de la convocatoria."""

    id_attend: int
    application_id: int
    staff_id: int
    attend_date: datetime | None = Field(
        default=None,
        description=(
            "Fecha y hora en que el laborante confirmó su disponibilidad. "
            "None = pendiente de respuesta."
        ),
    )
    approved: bool = Field(
        False,
        description="Indica si el coordinador aceptó al laborante para la actividad.",
    )
