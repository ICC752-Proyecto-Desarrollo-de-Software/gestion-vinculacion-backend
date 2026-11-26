"""Esquemas Pydantic para el módulo application_call (convocatorias).

Modela el flujo de postulación y selección según el modelo aprobado (v5 del PDF):
1. El coordinador abre una convocatoria (application_calls) para una actividad,
   opcionalmente restringiendo las carreras destinatarias (application_call_degrees).
2. Los laborantes habilitados postulan (call_applications) aceptando o rechazando.
3. El coordinador consulta las postulaciones en orden de llegada (application_responded_at)
   y confirma la selección: los elegidos pasan a "seleccionada" y quedan en
   activity_staff; el resto de las aceptadas pasa a "en_espera" y la convocatoria se cierra.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.application_call.models.application_call_model import CallStatus
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
)


class ActivityWindow(BaseModel):
    """Ventana de fecha de una actividad usada para validar disponibilidad."""

    activity_id: str
    start_datetime: datetime
    end_datetime: datetime


class EligibleStaffResponse(BaseModel):
    """Laborante elegible para una convocatoria creada por el coordinador."""

    model_config = ConfigDict(from_attributes=True)

    id_staff: int
    user_name: str
    user_lastname: str
    user_email: str
    degree_name: str
    faculty_name: str | None = None


class ApplicationCallCreate(BaseModel):
    """Datos para abrir una convocatoria (application_calls) sobre una actividad."""

    activity_id: str = Field(
        ...,
        max_length=1024,
        description=(
            "Identificador de la actividad convocada (id de Google Calendar, "
            "columna activities.id_activity de tipo String(1024))."
        ),
        examples=["abc123def456ghi789"],
    )
    degree_ids: list[int] | None = Field(
        default=None,
        description=(
            "Carreras destinatarias de la convocatoria (tabla "
            "application_call_degrees). 'null' o lista vacía significa que "
            "pueden postular laborantes de todas las carreras."
        ),
        examples=[[1, 3]],
    )
    faculty_ids: list[int] | None = Field(
        default=None,
        description=(
            "Facultades destinatarias de la convocatoria. El backend expande "
            "las facultades a todas sus carreras y las guarda en "
            "application_call_degrees."
        ),
        examples=[[1]],
    )


class CallCounts(BaseModel):
    """Conteo de postulaciones (call_applications) por estado dentro de una convocatoria."""

    aceptada: int = Field(
        0,
        description="Laborantes que aceptaron y aún no han sido seleccionados ni en espera.",
    )
    rechazada: int = Field(
        0,
        description="Laborantes que rechazaron la convocatoria.",
    )
    seleccionada: int = Field(
        0,
        description="Laborantes seleccionados para la actividad (registrados en activity_staff).",
    )
    en_espera: int = Field(
        0,
        description="Laborantes aceptados que quedaron en lista de espera tras confirmar la selección.",
    )


class ApplicationCallResponse(BaseModel):
    """Respuesta con los datos de una convocatoria y sus estadísticas."""

    id_call: int
    activity_id: str
    call_status: CallStatus
    call_created_at: datetime
    degree_ids: list[int] = Field(
        ...,
        description="Carreras destinatarias; vacío si pueden postular todas.",
    )
    counts: CallCounts
    eligible_staff: list[EligibleStaffResponse] | None = Field(
        default=None,
        description=(
            "Nómina de laborantes elegibles calculada al crear la convocatoria "
            "(solo para fines de notificación)."
        ),
    )


class CallApplicationCreate(BaseModel):
    """Datos para postular (aceptar o rechazar) a una convocatoria abierta."""

    status: Literal["aceptada", "rechazada"] = Field(
        "aceptada",
        description=(
            "Respuesta del laborante a la convocatoria. Solo se puede aceptar "
            "o rechazar al postular; los demás estados los asigna el coordinador."
        ),
        examples=["aceptada"],
    )


class CallApplicationResponse(BaseModel):
    """Respuesta de un laborante a una convocatoria, con sus datos de identificación."""

    id_application: int
    id_call: int
    staff_id: int
    status: ApplicationStatus
    responded_at: datetime = Field(
        ...,
        description=(
            "Fecha y hora de la última respuesta. Define el orden de llegada "
            "y la posición en la lista de espera."
        ),
    )
    staff_name: str
    staff_email: str
    degree_name: str | None = Field(
        default=None,
        description="Carrera del laborante; None si no tiene carrera registrada.",
    )


class ApplicationStatusUpdate(BaseModel):
    """Cambio de estado de una postulación por parte del coordinador."""

    status: ApplicationStatus = Field(
        ...,
        description=(
            "Nuevo estado de la postulación. El servicio valida las "
            "transiciones permitidas del diagrama de estados."
        ),
        examples=["seleccionada"],
    )


class ConfirmSelectionRequest(BaseModel):
    """Selección de laborantes a confirmar en una convocatoria (una sola transacción)."""

    selected_ids: list[int] = Field(
        ...,
        description=(
            "Identificadores de las postulaciones elegidas. Cada elegido pasa "
            "a 'seleccionada' y se registra en activity_staff; el resto de las "
            "'aceptada' pasa a 'en_espera' y la convocatoria se cierra. "
            "Lista vacía = cerrar sin seleccionar a nadie."
        ),
        examples=[[2, 5]],
    )


class AvailableCallResponse(BaseModel):
    """Convocatoria abierta visible para un laborante y su respuesta actual."""

    id_call: int
    activity_id: str
    call_status: CallStatus
    call_created_at: datetime
    degree_ids: list[int] = Field(
        ...,
        description="Carreras destinatarias; vacío si pueden postular todas.",
    )
    my_status: ApplicationStatus | None = Field(
        default=None,
        description=(
            "Respuesta del laborante autenticado en esta convocatoria. "
            "None si todavía no ha postulado."
        ),
        examples=["aceptada"],
    )


class MyActivityResponse(BaseModel):
    """Actividad en la que el laborante autenticado está asignado."""

    activity_id: str = Field(
        ...,
        description="Identificador de la actividad asignada (id de Google Calendar).",
    )
    assigned_at: datetime = Field(
        ...,
        description="Fecha y hora en que se asignó al laborante a la actividad.",
    )
    attended: bool | None = Field(
        ...,
        description=(
            "Asistencia del laborante {None: sin registrar; True: asistió; "
            "False: no asistió o se dio de baja}."
        ),
    )
    call_status: CallStatus | None = Field(
        default=None,
        description=(
            "Estado de la convocatoria asociada a la actividad. None si la "
            "asignación fue directa y la actividad no tiene convocatoria."
        ),
        examples=["abierta"],
    )


class StaffForAssignmentResponse(BaseModel):
    """Laborante aprobado disponible para asignación directa a una actividad."""

    model_config = ConfigDict(from_attributes=True)

    id_staff: int
    user_name: str
    user_lastname: str
    user_email: str
    degree_name: str | None = None
    faculty_name: str | None = None
    staff_status: str


class DirectAssignmentRequest(BaseModel):
    """Solicitud para asignar un laborante directamente a una actividad."""

    staff_id: int = Field(
        ...,
        description="Identificador del laborante a asignar directamente.",
    )
