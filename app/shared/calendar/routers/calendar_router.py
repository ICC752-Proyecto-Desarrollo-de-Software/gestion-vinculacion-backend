"""Router de endpoints REST para el servicio compartido de Google Calendar.

Gestiona el monitoreo de salud del servicio de Google Calendar y actúa como receptor
de notificaciones push (webhooks) y administración de canales de sincronización.
"""

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    status,
)
from loguru import logger

from app.auth.guards.auth_guard import coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.config import settings
from app.core.database.session import get_db
from app.shared.calendar.schemas.calendar_schema import (
    CalendarStopWatchRequest,
    CalendarWatchResponse,
)
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)
from app.shared.calendar.services.calendar_sync_service import CalendarSyncService

router = APIRouter(
    prefix="/calendar",
    tags=["Calendario"],
)


async def _run_background_sync(calendar_service: CalendarService) -> None:
    """Ejecuta la reconciliación de eventos en background abriendo una sesión limpia de BD.

    Args:
        calendar_service (CalendarService): Instancia del cliente de Google Calendar.
    """
    async for db in get_db():
        sync_svc = CalendarSyncService(db, calendar_service)
        try:
            await sync_svc.process_notification()
        except (RuntimeError, ValueError, OSError) as exc:
            logger.error(f"Error en tarea en segundo plano de sincronización: {exc}")
        break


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


@router.post(
    "/notifications",
    status_code=status.HTTP_200_OK,
    summary="Webhook receptor de notificaciones push de Google Calendar",
)
async def receive_calendar_notifications(
    background_tasks: BackgroundTasks,
    x_goog_channel_id: str | None = Header(default=None, alias="X-Goog-Channel-ID"),
    x_goog_channel_token: str | None = Header(
        default=None, alias="X-Goog-Channel-Token"
    ),
    x_goog_resource_state: str | None = Header(
        default=None, alias="X-Goog-Resource-State"
    ),
    calendar_service: CalendarService = Depends(get_calendar_service),
) -> dict[str, str]:
    """Recibe pings de Google Calendar ante cambios de eventos.

    Valida el token de seguridad del canal. Si el estado es 'sync', responde 200 inmediatamente.
    Si el estado es 'exists' o 'not_exists', responde 200 y encola la reconciliación en background.
    """
    # 1. Validar token de seguridad si está configurado en las variables de entorno
    if (
        settings.GOOGLE_CALENDAR_WEBHOOK_SECRET
        and x_goog_channel_token != settings.GOOGLE_CALENDAR_WEBHOOK_SECRET
    ):
        logger.warning(
            f"Intento de notificación push con token inválido: '{x_goog_channel_token}'"
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de verificación de canal inválido.",
        )

    logger.info(
        f"Notificación recibida de Google Calendar: Canal={x_goog_channel_id}, Estado={x_goog_resource_state}"
    )

    # 2. Handshake de confirmación inicial de Google Calendar
    if x_goog_resource_state == "sync":
        return {"status": "ok", "message": "Canal verificado exitosamente."}

    # 3. Encolar procesamiento en segundo plano para responder de inmediato a Google
    background_tasks.add_task(_run_background_sync, calendar_service)
    return {"status": "queued", "message": "Sincronización encolada en segundo plano."}


@router.post(
    "/watch",
    response_model=CalendarWatchResponse,
    status_code=status.HTTP_200_OK,
    summary="Iniciar suscripción a notificaciones push (Solo Coordinador)",
)
async def start_calendar_watch(
    callback_url: str,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    calendar_service: CalendarService = Depends(get_calendar_service),
) -> CalendarWatchResponse:
    """Registra un canal de notificaciones push en Google Calendar apuntando a callback_url."""
    try:
        return calendar_service.watch_events(
            callback_url=callback_url,
            token=settings.GOOGLE_CALENDAR_WEBHOOK_SECRET,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post(
    "/stop-watch",
    status_code=status.HTTP_200_OK,
    summary="Detener una suscripción activa a notificaciones push (Solo Coordinador)",
)
async def stop_calendar_watch(
    payload: CalendarStopWatchRequest,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    calendar_service: CalendarService = Depends(get_calendar_service),
) -> dict[str, str]:
    """Detiene la recepción de notificaciones push para un canal específico."""
    try:
        calendar_service.stop_watch(
            channel_id=payload.channel_id,
            resource_id=payload.resource_id,
        )
        return {
            "status": "success",
            "message": f"Canal {payload.channel_id} detenido exitosamente.",
        }
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
