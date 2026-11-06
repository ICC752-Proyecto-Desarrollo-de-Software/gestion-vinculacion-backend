"""Router de endpoints REST para el módulo de actividades de vinculación.

Expone las operaciones CRUD híbridas para coordinadores y usuarios autenticados.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_activity_recipients_provider
from app.auth.guards.auth_guard import auth_guard, coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.activities.models.activity_model import ActivityStatus, ActivityType
from app.modules.activities.schemas.activity_schema import (
    ActivityCreate,
    ActivityListResponse,
    ActivityResponse,
    ActivityUpdate,
)
from app.modules.activities.schemas.attendance_schema import (
    ActivityAttendanceBatchUpdateRequest,
    ActivityAttendanceBatchUpdateResponse,
    ActivityAttendanceListResponse,
    AttendanceItemUpdate,
)
from app.modules.activities.services.activity_service import (
    ActivityRecipientsProvider,
    ActivityService,
)
from app.modules.activities.services.attendance_service import AttendanceService
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)
from app.shared.notifications.services.notification_service import (
    NotificationService,
    get_notification_service,
)

router = APIRouter(
    prefix="/activities",
    tags=["Actividades"],
)


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar operatividad del módulo de actividades",
)
async def activities_status() -> dict[str, str]:
    """Comprueba que el router del módulo de actividades está operativo."""
    return {"status": "ok", "message": "El módulo activities está operativo."}


@router.get(
    "/",
    response_model=ActivityListResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar actividades programadas",
)
async def list_activities(
    time_min: datetime | None = Query(
        default=None,
        description="Fecha y hora mínima de inicio para filtrar actividades (ISO 8601).",
    ),
    time_max: datetime | None = Query(
        default=None,
        description="Fecha y hora máxima de término para filtrar actividades (ISO 8601).",
    ),
    activity_type: ActivityType | None = Query(
        default=None,
        description="Filtro opcional por tipo de actividad.",
    ),
    activity_status: ActivityStatus | None = Query(
        default=None,
        description="Filtro opcional por estado de actividad.",
    ),
    id_coordinator: int | None = Query(
        default=None,
        description="Filtro opcional por ID de coordinador responsable.",
    ),
    user: FirebaseUserSchema = Depends(auth_guard),
    db: AsyncSession = Depends(get_db),
    calendar_service: CalendarService = Depends(get_calendar_service),
) -> ActivityListResponse:
    """Lista las actividades combinando datos de PostgreSQL con Google Calendar.

    Accesible para todos los usuarios autenticados (coordinadores y laborantes).
    """
    service = ActivityService(db, calendar_service)
    return await service.list_activities(
        time_min=time_min,
        time_max=time_max,
        activity_type=activity_type,
        activity_status=activity_status,
        id_coordinator=id_coordinator,
    )


@router.get(
    "/{activity_id}",
    response_model=ActivityResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener detalle de una actividad",
)
async def get_activity(
    activity_id: str,
    user: FirebaseUserSchema = Depends(auth_guard),
    db: AsyncSession = Depends(get_db),
    calendar_service: CalendarService = Depends(get_calendar_service),
) -> ActivityResponse:
    """Obtiene el detalle completo de una actividad mediante su ID."""
    service = ActivityService(db, calendar_service)
    return await service.get_activity(activity_id)


@router.post(
    "/",
    response_model=ActivityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear una nueva actividad (Solo Coordinador)",
)
async def create_activity(
    data: ActivityCreate,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
    calendar_service: CalendarService = Depends(get_calendar_service),
) -> ActivityResponse:
    """Registra una actividad creando el evento en Google Calendar y persistiendo en PostgreSQL.

    Requiere rol de Coordinador.
    """
    service = ActivityService(db, calendar_service)
    return await service.create_activity(data, coordinator)


@router.patch(
    "/{activity_id}",
    response_model=ActivityResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar parcialmente una actividad (Solo Coordinador)",
)
async def update_activity(
    activity_id: str,
    data: ActivityUpdate,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
    recipients_provider: ActivityRecipientsProvider = Depends(
        get_activity_recipients_provider
    ),
) -> ActivityResponse:
    """Modifica una actividad en Google Calendar y en PostgreSQL.

    Requiere rol de Coordinador. Si cambia el horario, notifica por correo.
    """
    service = ActivityService(
        db,
        calendar_service,
        notification_service=notification_service,
        recipients_provider=recipients_provider,
    )
    return await service.update_activity(activity_id, data)


@router.delete(
    "/{activity_id}",
    status_code=status.HTTP_200_OK,
    summary="Cancelar una actividad (Solo Coordinador)",
)
async def cancel_activity(
    activity_id: str,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
    recipients_provider: ActivityRecipientsProvider = Depends(
        get_activity_recipients_provider
    ),
) -> dict[str, str]:
    """Cancela lógicamente una actividad en PostgreSQL y remueve el evento de Google Calendar.

    Requiere rol de Coordinador. Notifica por correo a los laborantes de la actividad.
    """
    service = ActivityService(
        db,
        calendar_service,
        notification_service=notification_service,
        recipients_provider=recipients_provider,
    )
    return await service.cancel_activity(activity_id)


@router.get(
    "/{activity_id}/attendance",
    response_model=ActivityAttendanceListResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar asistencia y horas trabajadas de una actividad (Solo Coordinador)",
)
async def get_activity_attendance(
    activity_id: str,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
) -> ActivityAttendanceListResponse:
    """Retorna la lista de laborantes asignados, su asistencia y el cómputo de horas trabajadas.

    Requiere rol de Coordinador.
    """
    service = AttendanceService(db)
    return await service.get_attendance(activity_id)


@router.patch(
    "/{activity_id}/attendance",
    response_model=ActivityAttendanceBatchUpdateResponse,
    status_code=status.HTTP_200_OK,
    summary="Registrar o actualizar asistencia por lote de una actividad (Solo Coordinador)",
)
async def update_activity_attendance(
    activity_id: str,
    data: ActivityAttendanceBatchUpdateRequest | list[AttendanceItemUpdate],
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    db: AsyncSession = Depends(get_db),
) -> ActivityAttendanceBatchUpdateResponse:
    """Actualiza atómicamente la asistencia de los laborantes asignados a la actividad.

    Requiere rol de Coordinador.
    """
    service = AttendanceService(db)
    return await service.update_attendance(activity_id, data)
