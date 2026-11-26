"""Router de endpoints REST del módulo application_call.

Implementa el flujo real de postulación y selección de laborantes en
convocatorias (abrir convocatoria, postular, listar y gestionar
postulaciones, confirmar selección).
"""

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_activity_lookup_service,
    get_schedule_service,
)
from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.activities.services.activity_lookup_service import (
    ActivityLookupService,
)
from app.modules.application_call.schemas.application_call_schema import (
    ApplicationCallCreate,
    ApplicationCallResponse,
    ApplicationStatusUpdate,
    AvailableCallResponse,
    CallApplicationCreate,
    CallApplicationResponse,
    ConfirmSelectionRequest,
    DirectAssignmentRequest,
    MyActivityResponse,
    StaffForAssignmentResponse,
)
from app.modules.application_call.services.application_call_service import (
    ApplicationCallService,
)
from app.modules.student_staff.services.schedule_service import ScheduleService
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)
from app.shared.notifications.services.notification_service import (
    NotificationService,
    get_notification_service,
)

router = APIRouter(
    prefix="/application-call",
    tags=["Convocatorias"],
)


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar estado del módulo de convocatorias",
)
async def application_call_module_status() -> dict[str, str]:
    """Comprueba que el router del módulo de convocatorias está operativo."""
    return {"status": "ok", "message": "El módulo application_call está operativo."}


@router.post(
    "/",
    response_model=ApplicationCallResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Abrir una convocatoria para una actividad (Solo Coordinador)",
)
async def create_application_call(
    data: ApplicationCallCreate,
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
    schedule_service: ScheduleService = Depends(get_schedule_service),
) -> ApplicationCallResponse:
    """Abre una convocatoria asociada a una actividad.

    `degree_ids` define las carreras habilitadas; si viene vacío o nulo, la
    convocatoria aplica a todas las carreras.
    """
    service = ApplicationCallService(
        db, calendar_service, notification_service, schedule_service
    )
    return await service.create_call(data)


@router.get(
    "/",
    response_model=list[ApplicationCallResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar convocatorias (Solo Coordinador)",
)
async def list_application_calls(
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> list[ApplicationCallResponse]:
    """Retorna todas las convocatorias con sus conteos de postulaciones."""
    service = ApplicationCallService(db)
    return await service.list_calls()


@router.get(
    "/available",
    response_model=list[AvailableCallResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar convocatorias disponibles para el laborante (Solo Laborante)",
)
async def list_available_calls(
    db: AsyncSession = Depends(get_db),
    student: FirebaseUserSchema = Depends(student_staff_guard),
    schedule_service: ScheduleService = Depends(get_schedule_service),
    activity_lookup_service: ActivityLookupService = Depends(
        get_activity_lookup_service
    ),
) -> list[AvailableCallResponse]:
    """Retorna las convocatorias abiertas visibles para el laborante autenticado."""
    service = ApplicationCallService(
        db, None, None, schedule_service, activity_lookup_service
    )
    return await service.list_available_calls(student)


@router.get(
    "/my-activities",
    response_model=list[MyActivityResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar actividades asignadas al laborante (Solo Laborante)",
)
async def list_my_activities(
    db: AsyncSession = Depends(get_db),
    student: FirebaseUserSchema = Depends(student_staff_guard),
) -> list[MyActivityResponse]:
    """Retorna las actividades en las que el laborante autenticado está asignado."""
    service = ApplicationCallService(db)
    return await service.list_my_activities(student)


@router.get(
    "/staff",
    response_model=list[StaffForAssignmentResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar laborantes para asignación directa (Solo Coordinador)",
)
async def list_staff_for_assignment(
    q: str | None = Query(
        default=None, description="Buscar por nombre, apellido o correo"
    ),
    degree_id: int | None = Query(default=None, description="Filtrar por carrera"),
    faculty_id: int | None = Query(default=None, description="Filtrar por facultad"),
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> list[StaffForAssignmentResponse]:
    """Lista laborantes aprobados para asignación directa a una actividad."""
    service = ApplicationCallService(db)
    return await service.list_staff_for_assignment(
        q=q, degree_id=degree_id, faculty_id=faculty_id
    )


@router.post(
    "/activities/{activity_id}/staff",
    status_code=status.HTTP_201_CREATED,
    summary="Asignar un laborante directamente a una actividad (Solo Coordinador)",
)
async def assign_staff_directly(
    activity_id: str = Path(..., description="Identificador de la actividad"),
    data: DirectAssignmentRequest = ...,
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
):
    """Asigna un laborante directamente a la actividad sin pasar por convocatoria.

    La asignación directa no valida disponibilidad horaria: es una decisión manual
    del coordinador y no forma parte del flujo de convocatorias.
    """
    service = ApplicationCallService(db, calendar_service, notification_service)
    return await service.assign_staff_directly(activity_id, data)


@router.get(
    "/{call_id}",
    response_model=ApplicationCallResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener una convocatoria por ID (Solo Coordinador)",
)
async def get_application_call(
    call_id: int,
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> ApplicationCallResponse:
    """Retorna una convocatoria por su identificador con sus conteos."""
    service = ApplicationCallService(db)
    return await service.get_call(call_id)


@router.post(
    "/{call_id}/applications",
    response_model=CallApplicationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Postular a una convocatoria (Solo Laborante)",
)
async def create_application(
    call_id: int,
    data: CallApplicationCreate,
    db: AsyncSession = Depends(get_db),
    student: FirebaseUserSchema = Depends(student_staff_guard),
    schedule_service: ScheduleService = Depends(get_schedule_service),
) -> CallApplicationResponse:
    """Registra (o actualiza) la respuesta del laborante en la convocatoria.

    La respuesta es 'aceptada' o 'rechazada'; mientras la convocatoria esté
    abierta, el laborante puede cambiarla. Requiere perfil aprobado y carrera
    habilitada.
    """
    service = ApplicationCallService(db, None, None, schedule_service)
    return await service.create_application(student, call_id, data)


@router.get(
    "/{call_id}/applications",
    response_model=list[CallApplicationResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar postulaciones de una convocatoria (Solo Coordinador)",
)
async def list_applications(
    call_id: int,
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> list[CallApplicationResponse]:
    """Retorna las postulaciones ordenadas por orden cronológico de llegada."""
    service = ApplicationCallService(db)
    return await service.list_applications(call_id)


@router.patch(
    "/{call_id}/applications",
    response_model=ApplicationCallResponse,
    status_code=status.HTTP_200_OK,
    summary="Confirmar la selección y cerrar la convocatoria (Solo Coordinador)",
)
async def confirm_selection(
    call_id: int,
    data: ConfirmSelectionRequest,
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
) -> ApplicationCallResponse:
    """Confirma la selección en una sola transacción y cierra la convocatoria.

    Los elegidos pasan a 'seleccionada' (y se registran en activity_staff),
    el resto de las aceptadas a 'en_espera'. Una selección vacía es válida
    y cierra la convocatoria sin seleccionados..
    """
    service = ApplicationCallService(db, calendar_service, notification_service)
    return await service.confirm_selection(call_id, data)


@router.patch(
    "/{call_id}/applications/{application_id}",
    response_model=CallApplicationResponse,
    status_code=status.HTTP_200_OK,
    summary="Cambiar el estado de una postulación (Solo Coordinador)",
)
async def update_application_status(
    call_id: int,
    application_id: int,
    data: ApplicationStatusUpdate,
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
) -> CallApplicationResponse:
    """Cambia una postulación según the diagrama de transiciones de estados.

    'aceptada' ↔ 'rechazada' solo with the convocatoria abierta; 'aceptada' →
    'seleccionada' o 'en_espera'; 'en_espera' → 'seleccionada'.
    """
    service = ApplicationCallService(db, calendar_service, notification_service)
    return await service.update_application_status(call_id, application_id, data)
