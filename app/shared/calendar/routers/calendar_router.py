"""Router de endpoints REST para el servicio compartido de Google Calendar.

Gestiona el monitoreo de salud del servicio de Google Calendar y actúa como receptor
de notificaciones push (webhooks) y administración de canales de sincronización.
"""

import asyncio
import hmac

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    status,
)
from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from app.auth.guards.auth_guard import coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.config import settings
from app.core.database.session import SessionLocal
from app.shared.calendar.schemas.calendar_schema import (
    CalendarStopWatchRequest,
    CalendarWatchResponse,
)
from app.shared.calendar.services.calendar_service import (
    CalendarError,
    CalendarService,
    CalendarTimeoutError,
    CalendarUnavailableError,
    get_calendar_service,
)
from app.shared.calendar.services.calendar_state_store import calendar_state_store
from app.shared.calendar.services.calendar_sync_service import CalendarSyncService

router = APIRouter(
    prefix="/calendar",
    tags=["Calendario"],
)


def _get_configured_webhook_secret() -> str:
    """Obtiene el secreto de webhook configurado o cadena vacía si no existe."""
    secret = settings.GOOGLE_CALENDAR_WEBHOOK_SECRET
    if secret is None:
        return ""
    return secret.get_secret_value().strip()


async def _run_background_sync(calendar_service: CalendarService) -> None:
    """Ejecuta la reconciliación incremental en background abriendo una sesión limpia de BD.

    Args:
        calendar_service (CalendarService): Instancia del cliente de Google Calendar.
    """
    async with SessionLocal() as db:
        sync_svc = CalendarSyncService(db, calendar_service)
        sync_token = calendar_state_store.get_sync_token()
        try:
            next_token = await sync_svc.process_notification(sync_token=sync_token)
            if next_token is not None:
                calendar_state_store.set_sync_token(next_token)
        except (
            SQLAlchemyError,
            CalendarError,
            RuntimeError,
            ValueError,
            OSError,
        ) as exc:
            logger.error(f"Error en tarea en segundo plano de sincronización: {exc}")


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar estado de conectividad con Google Calendar",
)
async def calendar_status(
    service: CalendarService = Depends(get_calendar_service),
) -> dict[str, str]:
    """Comprueba si las credenciales de servicio están disponibles y la API responde."""
    try:
        await asyncio.to_thread(service.get_client)
        return {
            "status": "ok",
            "message": "Módulo de Google Calendar configurado e inicializado correctamente.",
        }
    except (CalendarError, RuntimeError, ValueError, FileNotFoundError, OSError) as exc:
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

    Valida el token de seguridad del canal en modo cerrado. Si el estado es 'sync',
    responde 200 inmediatamente. Si es 'exists' o 'not_exists', encola la reconciliación.
    """
    secret = _get_configured_webhook_secret()
    if not secret:
        logger.error(
            "Notificación push rechazada: GOOGLE_CALENDAR_WEBHOOK_SECRET no configurado."
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook de Google Calendar no configurado.",
        )

    if x_goog_channel_token is None or not hmac.compare_digest(
        x_goog_channel_token, secret
    ):
        logger.warning("Intento de notificación push con token inválido.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de verificación de canal inválido.",
        )

    logger.info(
        f"Notificación recibida de Google Calendar: Canal={x_goog_channel_id}, Estado={x_goog_resource_state}"
    )

    if x_goog_resource_state == "sync":
        return {"status": "ok", "message": "Canal verificado exitosamente."}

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
    secret = _get_configured_webhook_secret()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GOOGLE_CALENDAR_WEBHOOK_SECRET no configurado.",
        )

    try:
        return await asyncio.to_thread(
            calendar_service.watch_events,
            callback_url=callback_url,
            token=secret,
        )
    except CalendarTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except CalendarUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (CalendarError, RuntimeError) as exc:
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
        await asyncio.to_thread(
            calendar_service.stop_watch,
            channel_id=payload.channel_id,
            resource_id=payload.resource_id,
        )
        return {
            "status": "success",
            "message": f"Canal {payload.channel_id} detenido exitosamente.",
        }
    except CalendarTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except CalendarUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (CalendarError, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
