"""Router de endpoints REST para el servicio compartido de Google Calendar.
Permite consultar, programar, modificar y cancelar eventos de actividades
en Google Calendar con control de acceso basado en roles (RBAC).
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.guards.auth_guard import auth_guard, coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
)
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)

router = APIRouter(
    prefix="/calendar",
    tags=["Calendario"],
)


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar estado de conectividad con Google Calendar",
)
async def calendar_status(
    service: CalendarService = Depends(get_calendar_service),
) -> dict:
    """Comprueba si las credenciales de servicio están disponibles y la API responde."""
    try:
        service.get_client()
        return {
            "status": "ok",
            "message": "Módulo de Google Calendar configurado e inicializado correctamente.",
        }
    except (RuntimeError, ValueError, FileNotFoundError, OSError) as exc:
        return {
            "status": "degraded",
            "message": f"Servicio de Google Calendar no disponible: {exc}",
        }


@router.get(
    "/events",
    response_model=CalendarEventListResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar eventos programados en Google Calendar",
)
async def list_events(
    time_min: datetime | None = Query(
        default=None,
        description="Fecha y hora mínima de inicio para filtrar eventos (formato ISO 8601).",
    ),
    time_max: datetime | None = Query(
        default=None,
        description="Fecha y hora máxima de término para filtrar eventos (formato ISO 8601).",
    ),
    max_results: int = Query(
        default=50,
        ge=1,
        le=250,
        description="Cantidad máxima de eventos a recuperar.",
    ),
    user: FirebaseUserSchema = Depends(auth_guard),
    service: CalendarService = Depends(get_calendar_service),
) -> CalendarEventListResponse:
    """Obtiene la lista de eventos agendados en Google Calendar.
    Accesible para todos los usuarios autenticados (coordinadores y laborantes).
    """
    try:
        return service.list_events(
            time_min=time_min,
            time_max=time_max,
            max_results=max_results,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.get(
    "/events/{event_id}",
    response_model=CalendarEventResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener detalle de un evento específico en Google Calendar",
)
async def get_event(
    event_id: str,
    user: FirebaseUserSchema = Depends(auth_guard),
    service: CalendarService = Depends(get_calendar_service),
) -> CalendarEventResponse:
    """Recupera la información completa de un evento de Google Calendar mediante su ID."""
    try:
        return service.get_event(event_id=event_id)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.post(
    "/events",
    response_model=CalendarEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un nuevo evento en Google Calendar para una actividad (Solo Coordinador)",
)
async def create_event(
    event_data: CalendarEventCreate,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    service: CalendarService = Depends(get_calendar_service),
) -> CalendarEventResponse:
    """Registra una actividad en el calendario de Google Calendar y opcionalmente
    notifica a los participantes/laborantes asignados.
    Requiere rol de Coordinador.
    """
    if event_data.end_time <= event_data.start_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La fecha/hora de término debe ser posterior a la fecha/hora de inicio.",
        )

    try:
        return service.create_event(event_data=event_data)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.patch(
    "/events/{event_id}",
    response_model=CalendarEventResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar un evento existente en Google Calendar (Solo Coordinador)",
)
async def update_event(
    event_id: str,
    event_data: CalendarEventUpdate,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    service: CalendarService = Depends(get_calendar_service),
) -> CalendarEventResponse:
    """Modifica fecha, horario, ubicación o asistentes de una actividad programada.
    Requiere rol de Coordinador.
    """
    if (
        event_data.start_time is not None
        and event_data.end_time is not None
        and event_data.end_time <= event_data.start_time
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La fecha/hora de término debe ser posterior a la fecha/hora de inicio.",
        )

    try:
        return service.update_event(
            event_id=event_id,
            event_data=event_data,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.delete(
    "/events/{event_id}",
    status_code=status.HTTP_200_OK,
    summary="Eliminar/cancelar un evento en Google Calendar (Solo Coordinador)",
)
async def delete_event(
    event_id: str,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    service: CalendarService = Depends(get_calendar_service),
) -> dict:
    """Cancela y elimina un evento de Google Calendar.
    Requiere rol de Coordinador.
    """
    try:
        service.delete_event(event_id=event_id)
        return {
            "status": "success",
            "message": f"Evento {event_id} eliminado exitosamente de Google Calendar.",
        }
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
