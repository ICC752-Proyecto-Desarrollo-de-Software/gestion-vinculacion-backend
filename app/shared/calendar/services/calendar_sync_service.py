"""Servicio de reconciliación incremental de eventos de Google Calendar hacia PostgreSQL.

Maneja la recepción de pings de notificación push, consulta los cambios producidos
en Google Calendar y actualiza la tabla `activities` de forma idempotente.
Modularizado en funciones de propósito único con documentación detallada.
"""

from datetime import datetime
from typing import Any

from googleapiclient.errors import HttpError
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.coordinator_model import Coordinator
from app.auth.models.user_model import User
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.repositories.activity_repository import ActivityRepository
from app.shared.calendar.services.calendar_service import (
    CalendarEventNotFoundError,
    CalendarService,
)
from app.shared.time_utils import SANTIAGO_TZ, ensure_santiago


async def resolve_coordinator_by_email(db: AsyncSession, email: str | None) -> int:
    """Obtiene el ID numérico de coordinador asociado a un correo o asigna el predeterminado.

    Busca en las tablas `users` y `coordinators` el registro que coincida con el correo provisto.
    Si no existe o el correo es nulo, retorna el primer coordinador registrado en la base de datos.

    Args:
        db (AsyncSession): Sesión activa de base de datos.
        email (str | None): Correo electrónico del creador u organizador del evento.

    Returns:
        int: Identificador `id_coordinator` asignable en la tabla `activities`.

    Raises:
        RuntimeError: Si no existe ningún coordinador registrado en la base de datos.
    """
    if email:
        stmt = (
            select(Coordinator.id_coordinator)
            .join(User, Coordinator.coordinator_id_user == User.id_user)
            .where(User.user_email == email)
        )
        result = await db.execute(stmt)
        coord_id = result.scalar_one_or_none()
        if coord_id is not None:
            return coord_id

    # Fallback al primer coordinador disponible del sistema
    fallback_stmt = (
        select(Coordinator.id_coordinator)
        .order_by(Coordinator.id_coordinator.asc())
        .limit(1)
    )
    fallback_res = await db.execute(fallback_stmt)
    default_coord_id = fallback_res.scalar_one_or_none()

    if default_coord_id is None:
        raise RuntimeError(
            "No se puede asociar la actividad: no existen coordinadores registrados en la base de datos."
        )

    logger.warning(
        f"Correo de creador '{email}' no coincide con ningún coordinador. Asociando al ID default {default_coord_id}."
    )
    return default_coord_id


def parse_event_datetime(date_dict: dict[str, Any]) -> datetime:
    """Convierte un objeto de fecha/hora de Google Calendar a un objeto datetime nativo.

    Garantiza que el valor retornado siempre sea timezone-aware en la zona de Santiago.

    Args:
        date_dict (dict[str, Any]): Diccionario con clave 'dateTime' o 'date'.

    Returns:
        datetime: Objeto datetime normalizado con zona horaria.
    """
    date_str = date_dict.get("dateTime") or date_dict.get("date")
    if not date_str:
        return datetime.now(SANTIAGO_TZ)
    return ensure_santiago(datetime.fromisoformat(date_str))


async def _handle_cancelled_event(
    activity_repo: ActivityRepository,
    event_id: str,
) -> None:
    """Actualiza el estado de una actividad a cancelada en PostgreSQL si existe.

    Args:
        activity_repo (ActivityRepository): Repositorio de actividades.
        event_id (str): Identificador del evento cancelado en Google Calendar.
    """
    activity = await activity_repo.get_by_id(event_id)
    if activity and activity.activity_status != ActivityStatus.CANCELLED:
        await activity_repo.update_status(activity, ActivityStatus.CANCELLED)
        logger.info(
            f"Actividad {event_id} actualizada a 'cancelada' por notificación de Calendar."
        )


async def _handle_existing_event_update(
    activity_repo: ActivityRepository,
    activity: Activity,
    raw_event: dict[str, Any],
) -> None:
    """Actualiza las fechas de una actividad existente si difieren con las de Google Calendar.

    Args:
        activity_repo (ActivityRepository): Repositorio de actividades.
        activity (Activity): Instancia existente en la base de datos.
        raw_event (dict[str, Any]): Datos crudos del evento desde Google Calendar.
    """
    start_dt = parse_event_datetime(raw_event.get("start", {}))
    end_dt = parse_event_datetime(raw_event.get("end", {}))

    changed = False
    if activity.activity_start_datetime != start_dt:
        activity.activity_start_datetime = start_dt
        changed = True
    if activity.activity_end_datetime != end_dt:
        activity.activity_end_datetime = end_dt
        changed = True

    if (
        activity.activity_status == ActivityStatus.CANCELLED
        and raw_event.get("status") == "confirmed"
    ):
        activity.activity_status = ActivityStatus.SCHEDULED
        changed = True

    if changed:
        await activity_repo.update(activity)
        logger.info(
            f"Fechas/estado de actividad {activity.id_activity} sincronizadas desde Calendar."
        )


async def _handle_new_external_event(
    db: AsyncSession,
    activity_repo: ActivityRepository,
    raw_event: dict[str, Any],
) -> None:
    """Crea una nueva fila en `activities` para un evento originado en Google Calendar UI.

    Args:
        db (AsyncSession): Sesión activa de base de datos.
        activity_repo (ActivityRepository): Repositorio de actividades.
        raw_event (dict[str, Any]): Datos crudos del evento recibido de Google Calendar.
    """
    event_id = raw_event["id"]
    start_dt = parse_event_datetime(raw_event.get("start", {}))
    end_dt = parse_event_datetime(raw_event.get("end", {}))

    creator_email = raw_event.get("creator", {}).get("email") or raw_event.get(
        "organizer", {}
    ).get("email")
    coord_id = await resolve_coordinator_by_email(db, creator_email)

    new_activity = Activity(
        id_activity=event_id,
        activity_start_datetime=start_dt,
        activity_end_datetime=end_dt,
        activity_type=ActivityType.OTHER,
        activity_status=ActivityStatus.SCHEDULED,
        activity_hourly_payment=None,
        activity_id_coordinator=coord_id,
    )
    await activity_repo.create(new_activity)
    logger.info(
        f"Nueva actividad {event_id} registrada en PostgreSQL desde Google Calendar UI."
    )


async def reconcile_single_event(
    db: AsyncSession,
    activity_repo: ActivityRepository,
    raw_event: dict[str, Any] | str,
    calendar_service: CalendarService | None = None,
) -> None:
    """Reconcilia un único evento modificado contra la base de datos PostgreSQL.

    Args:
        db (AsyncSession): Sesión activa de base de datos.
        activity_repo (ActivityRepository): Repositorio de actividades.
        raw_event (dict[str, Any] | str): Datos del evento en Google Calendar o su identificador único.
        calendar_service (CalendarService | None): Instancia del cliente de Google Calendar (opcional).
    """
    if isinstance(raw_event, str):
        if calendar_service is not None:
            await reconcile_event_by_id(db, activity_repo, calendar_service, raw_event)
            return
        event_id = raw_event
        raw_event = {"id": event_id}
    else:
        event_id = raw_event.get("id")

    if not event_id:
        return

    is_cancelled = raw_event.get("status") == "cancelled"
    if is_cancelled:
        await _handle_cancelled_event(activity_repo, event_id)
        return

    existing = await activity_repo.get_by_id(event_id)
    if existing:
        await _handle_existing_event_update(activity_repo, existing, raw_event)
    else:
        await _handle_new_external_event(db, activity_repo, raw_event)


async def reconcile_event_by_id(
    db: AsyncSession,
    activity_repo: ActivityRepository,
    calendar_service: CalendarService,
    event_id: str,
) -> None:
    """Verifica y reconcilia un evento individual consultando a Google Calendar.

    Si Google Calendar devuelve 404 (o CalendarEventNotFoundError) estando el servicio
    saludable (no error de red ni 502/503), actualiza el estado de la actividad a
    ActivityStatus.CANCELLED en PostgreSQL.
    Ante errores de red (ConnectionError, TimeoutError, OSError) o errores HTTP 502/503,
    no se muta el estado de la base de datos para evitar cancelaciones erróneas.

    Args:
        db (AsyncSession): Sesión activa de base de datos.
        activity_repo (ActivityRepository): Repositorio de actividades.
        calendar_service (CalendarService): Cliente de Google Calendar.
        event_id (str): Identificador único del evento en Google Calendar.
    """
    try:
        event_data = calendar_service.get_event(event_id)
        raw_event: dict[str, Any] = (
            event_data.model_dump()
            if hasattr(event_data, "model_dump")
            else (
                event_data.dict() if hasattr(event_data, "dict") else dict(event_data)
            )
        )
        await reconcile_single_event(db, activity_repo, raw_event, calendar_service)
    except CalendarEventNotFoundError:
        logger.info(
            f"Evento {event_id} no encontrado en Google Calendar (404 con servicio saludable). "
            "Marcando actividad como cancelada en PostgreSQL."
        )
        await _handle_cancelled_event(activity_repo, event_id)
    except (ConnectionError, TimeoutError, OSError) as exc:
        logger.warning(
            f"Error de conectividad de red al consultar evento {event_id}: {exc}. "
            "No se muta el estado de la actividad en PostgreSQL."
        )
        raise
    except HttpError as exc:
        status_code = (
            getattr(exc.resp, "status", None)
            if hasattr(exc, "resp")
            else getattr(exc, "status_code", None)
        )
        if status_code == 404 or str(status_code) == "404":
            logger.info(
                f"Evento {event_id} respondió 404 en Google Calendar. Marcando como cancelada."
            )
            await _handle_cancelled_event(activity_repo, event_id)
        elif status_code in (502, 503) or str(status_code) in ("502", "503"):
            logger.warning(
                f"Google Calendar no disponible ({status_code}) para evento {event_id}. "
                "No se muta el estado de la actividad en PostgreSQL."
            )
            raise
        else:
            logger.error(f"Error HTTP inesperado al consultar evento {event_id}: {exc}")
            raise
    except RuntimeError as exc:
        cause = exc.__cause__
        if isinstance(cause, (ConnectionError, TimeoutError, OSError)):
            logger.warning(
                f"Error de red encapsulado al consultar evento {event_id}: {cause}. "
                "No se muta el estado en la base de datos."
            )
            raise
        if isinstance(cause, HttpError):
            code = getattr(cause.resp, "status", None)
            if code == 404 or str(code) == "404":
                await _handle_cancelled_event(activity_repo, event_id)
                return
            if code in (502, 503) or str(code) in ("502", "503"):
                logger.warning(
                    f"Servidor respondió {code} para evento {event_id}. Preservando estado en base de datos."
                )
                raise
        exc_str = str(exc).lower()
        if "502" in exc_str or "503" in exc_str or "red o conexión" in exc_str:
            logger.warning(
                f"Fallo de servidor/red reportado para evento {event_id}: {exc}. Preservando estado."
            )
            raise
        if "404" in exc_str or "no encontrado" in exc_str:
            await _handle_cancelled_event(activity_repo, event_id)
            return
        raise


class CalendarSyncService:
    """Servicio orquestador de la sincronización de notificaciones push de Google Calendar."""

    def __init__(self, db: AsyncSession, calendar_service: CalendarService) -> None:
        """Inicializa el servicio con sus dependencias.

        Args:
            db (AsyncSession): Sesión activa de base de datos.
            calendar_service (CalendarService): Cliente adaptador de Google Calendar.
        """
        self.db = db
        self.calendar_service = calendar_service
        self.activity_repo = ActivityRepository(db)

    async def process_notification(self, sync_token: str | None = None) -> str | None:
        """Procesa una notificación de cambio consultando y reconciliando eventos modificados.

        Args:
            sync_token (str | None): Token previo de sincronización incremental.

        Returns:
            str | None: Nuevo token de sincronización `nextSyncToken` para futuras llamadas.
        """
        try:
            items, next_token = self.calendar_service.list_events_incremental(
                sync_token=sync_token,
                show_deleted=True,
            )
            logger.info(
                f"Reconciliando {len(items)} eventos modificados desde Google Calendar."
            )

            for event in items:
                await reconcile_single_event(
                    self.db, self.activity_repo, event, self.calendar_service
                )

            return next_token
        except Exception as exc:
            logger.error(f"Fallo durante la reconciliación de Google Calendar: {exc}")
            raise

    async def reconcile_event_by_id(self, event_id: str) -> None:
        """Verifica y reconcilia un evento individual consultando su estado a Google Calendar.

        Args:
            event_id (str): Identificador único del evento en Google Calendar.
        """
        await reconcile_event_by_id(
            self.db, self.activity_repo, self.calendar_service, event_id
        )
