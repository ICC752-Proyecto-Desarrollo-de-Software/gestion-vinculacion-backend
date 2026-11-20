"""Servicio de reconciliación de eventos de Google Calendar hacia PostgreSQL para actividades.

Maneja la recepción de eventos de Google Calendar (creados, modificados o cancelados),
consulta los cambios y actualiza la tabla `activities` de forma idempotente.
"""

from datetime import datetime, timedelta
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
    """Obtiene el ID de coordinador asociado a un correo o asigna el predeterminado."""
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


def parse_event_datetime(
    date_val: dict[str, Any] | datetime | str | None,
) -> datetime:
    """Convierte un objeto de fecha/hora de Google Calendar a datetime en Santiago."""
    if isinstance(date_val, datetime):
        return ensure_santiago(date_val)
    if isinstance(date_val, str) and date_val:
        try:
            return ensure_santiago(datetime.fromisoformat(date_val))
        except ValueError, TypeError:
            pass
    if isinstance(date_val, dict):
        date_str = date_val.get("dateTime") or date_val.get("date")
        if date_str:
            try:
                return ensure_santiago(datetime.fromisoformat(date_str))
            except ValueError, TypeError:
                pass
    return datetime.now(SANTIAGO_TZ)


def _extract_event_datetime(
    raw_event: dict[str, Any],
    key: str,
    fallback_key: str,
) -> datetime | None:
    """Extrae un datetime del evento soportando estructura anidada o esquema plano."""
    val = raw_event.get(key)
    if val is not None:
        if isinstance(val, dict) and (val.get("dateTime") or val.get("date")):
            return parse_event_datetime(val)
        if isinstance(val, (datetime, str)):
            return parse_event_datetime(val)

    fallback_val = raw_event.get(fallback_key)
    if fallback_val is not None:
        return parse_event_datetime(fallback_val)

    return None


async def _handle_cancelled_event(
    activity_repo: ActivityRepository,
    event_id: str,
) -> None:
    """Actualiza el estado de una actividad a cancelada en PostgreSQL si existe."""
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
    """Actualiza las fechas de una actividad existente si difieren con las de Google Calendar."""
    start_dt = _extract_event_datetime(raw_event, "start", "start_time")
    end_dt = _extract_event_datetime(raw_event, "end", "end_time")

    changed = False
    if start_dt is not None and activity.activity_start_datetime != start_dt:
        activity.activity_start_datetime = start_dt
        changed = True
    if end_dt is not None and activity.activity_end_datetime != end_dt:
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
    """Crea una nueva fila en `activities` para un evento originado en Google Calendar UI."""
    event_id = raw_event["id"]
    start_dt = _extract_event_datetime(raw_event, "start", "start_time")
    if start_dt is None:
        start_dt = datetime.now(SANTIAGO_TZ)

    end_dt = _extract_event_datetime(raw_event, "end", "end_time")
    if end_dt is None or end_dt <= start_dt:
        end_dt = start_dt + timedelta(hours=1)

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


def _fetch_raw_calendar_event(
    calendar_service: CalendarService, event_id: str
) -> dict[str, Any]:
    """Obtiene el evento desde Google Calendar y lo normaliza a diccionario."""
    event_data = calendar_service.get_event(event_id)
    if hasattr(event_data, "model_dump"):
        data = event_data.model_dump()
    elif hasattr(event_data, "dict"):
        data = event_data.dict()
    else:
        data = dict(event_data)

    if "start_time" in data and "start" not in data and data["start_time"]:
        st = ensure_santiago(data["start_time"])
        data["start"] = {
            "dateTime": st.isoformat(),
            "timeZone": data.get("time_zone", "America/Santiago"),
        }
    if "end_time" in data and "end" not in data and data["end_time"]:
        et = ensure_santiago(data["end_time"])
        data["end"] = {
            "dateTime": et.isoformat(),
            "timeZone": data.get("time_zone", "America/Santiago"),
        }

    return data


async def _handle_http_reconcile_error(
    activity_repo: ActivityRepository, event_id: str, exc: HttpError
) -> None:
    """Maneja respuestas HTTP de Google Calendar según su código de estado."""
    status_code = (
        getattr(exc.resp, "status", None)
        if hasattr(exc, "resp")
        else getattr(exc, "status_code", None)
    )
    if str(status_code) == "404":
        logger.info(
            f"Evento {event_id} respondió 404 en Google Calendar. Marcando como cancelada."
        )
        await _handle_cancelled_event(activity_repo, event_id)
    elif str(status_code) in ("502", "503"):
        logger.warning(
            f"Google Calendar no disponible ({status_code}) para evento {event_id}. "
            "No se muta el estado de la actividad en PostgreSQL."
        )
        raise exc
    else:
        logger.error(f"Error HTTP inesperado al consultar evento {event_id}: {exc}")
        raise exc


async def _handle_runtime_reconcile_error(
    activity_repo: ActivityRepository, event_id: str, exc: RuntimeError
) -> None:
    """Evalúa errores RuntimeError para detectar caídas de red o 404/502/503 encapsulados."""
    cause = exc.__cause__
    if isinstance(cause, (ConnectionError, TimeoutError, OSError)):
        logger.warning(
            f"Error de red encapsulado al consultar evento {event_id}: {cause}. "
            "No se muta el estado en la base de datos."
        )
        raise exc
    if isinstance(cause, HttpError):
        code = getattr(cause.resp, "status", None)
        if str(code) == "404":
            await _handle_cancelled_event(activity_repo, event_id)
            return
        if str(code) in ("502", "503"):
            logger.warning(
                f"Servidor respondió {code} para evento {event_id}. Preservando estado en base de datos."
            )
            raise exc

    exc_str = str(exc).lower()
    if any(k in exc_str for k in ("502", "503", "red o conexión")):
        logger.warning(
            f"Fallo de servidor/red reportado para evento {event_id}: {exc}. Preservando estado."
        )
        raise exc
    if any(k in exc_str for k in ("404", "no encontrado")):
        await _handle_cancelled_event(activity_repo, event_id)
        return
    raise exc


async def _handle_reconcile_exception(
    activity_repo: ActivityRepository,
    event_id: str,
    exc: Exception,
) -> None:
    """Maneja las excepciones originadas al consultar un evento en Google Calendar."""
    if isinstance(exc, CalendarEventNotFoundError):
        logger.info(
            f"Evento {event_id} no encontrado en Google Calendar (404 con servicio saludable). "
            "Marcando actividad como cancelada en PostgreSQL."
        )
        await _handle_cancelled_event(activity_repo, event_id)
    elif isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        logger.warning(
            f"Error de conectividad de red al consultar evento {event_id}: {exc}. "
            "No se muta el estado de la actividad en PostgreSQL."
        )
        raise exc
    elif isinstance(exc, HttpError):
        await _handle_http_reconcile_error(activity_repo, event_id, exc)
    elif isinstance(exc, RuntimeError):
        await _handle_runtime_reconcile_error(activity_repo, event_id, exc)
    else:
        raise exc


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
    Ante errores de red o errores HTTP 502/503, no se muta el estado en base de datos.

    Args:
        db (AsyncSession): Sesión activa de base de datos.
        activity_repo (ActivityRepository): Repositorio de actividades.
        calendar_service (CalendarService): Cliente de Google Calendar.
        event_id (str): Identificador único del evento en Google Calendar.
    """
    try:
        raw_event = _fetch_raw_calendar_event(calendar_service, event_id)
        await reconcile_single_event(db, activity_repo, raw_event, calendar_service)
    except (
        CalendarEventNotFoundError,
        ConnectionError,
        TimeoutError,
        OSError,
        HttpError,
        RuntimeError,
    ) as exc:
        await _handle_reconcile_exception(activity_repo, event_id, exc)


class ActivitySyncService:
    """Servicio de aplicación para conciliar eventos de Google Calendar con la base de datos de actividades."""

    def __init__(
        self,
        db: AsyncSession,
        calendar_service: CalendarService | None = None,
        activity_repo: ActivityRepository | None = None,
    ) -> None:
        """Inicializa el servicio con sesión de base de datos y cliente de calendario.

        Args:
            db (AsyncSession): Sesión activa de base de datos.
            calendar_service (CalendarService | None): Cliente adaptador de Google Calendar.
            activity_repo (ActivityRepository | None): Repositorio de actividades (opcional).
        """
        self.db = db
        self.calendar_service = calendar_service
        self.activity_repo = activity_repo or ActivityRepository(db)

    async def reconcile_single_event(
        self,
        raw_event: dict[str, Any] | str,
        calendar_service: CalendarService | None = None,
    ) -> None:
        """Reconcilia un único evento contra la tabla de actividades.

        Args:
            raw_event (dict[str, Any] | str): Datos crudos del evento o su id.
            calendar_service (CalendarService | None): Cliente de Calendar opcional.
        """
        cal = calendar_service or self.calendar_service
        await reconcile_single_event(self.db, self.activity_repo, raw_event, cal)

    async def reconcile_event_by_id(
        self,
        event_id: str,
        calendar_service: CalendarService | None = None,
    ) -> None:
        """Reconcilia un evento individual consultando a Google Calendar.

        Args:
            event_id (str): Identificador único del evento en Google Calendar.
            calendar_service (CalendarService | None): Cliente de Calendar opcional.
        """
        cal = calendar_service or self.calendar_service
        if cal is None:
            raise ValueError(
                "calendar_service es requerido para reconcile_event_by_id."
            )
        await reconcile_event_by_id(self.db, self.activity_repo, cal, event_id)
