"""Servicio de lógica de negocio para la gestión de actividades de vinculación.

Orquesta el modelo híbrido entre PostgreSQL (persistencia relacional, tipos, estados, pagos)
y Google Calendar API (títulos, descripciones, ubicaciones y eventos de calendario).
Diseñado modularmente con funciones privadas de propósito único y documentación detallada.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime

from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.coordinator_model import Coordinator
from app.auth.models.user_model import User
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.repositories.activity_repository import ActivityRepository
from app.modules.activities.schemas.activity_schema import (
    ActivityCreate,
    ActivityListResponse,
    ActivityResponse,
    ActivityUpdate,
)
from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventResponse,
    CalendarEventUpdate,
)
from app.shared.calendar.services.calendar_service import (
    CalendarEventNotFoundError,
    CalendarService,
)
from app.shared.notifications.schemas.notification_schema import (
    ActivityCancelledPayload,
    ActivityInfo,
    ActivityRescheduledPayload,
    RecipientInfo,
)
from app.shared.notifications.services.notification_service import NotificationService
from app.shared.time_utils import ensure_santiago

# Contrato que define `activities` para obtener los laborantes de una actividad;
# lo implementa `application_call` y se inyecta desde la capa de ensamblaje.
ActivityRecipientsProvider = Callable[[str], Awaitable[list[RecipientInfo]]]


async def _resolve_coordinator_id(db: AsyncSession, user: FirebaseUserSchema) -> int:
    """Obtiene el identificador numérico de coordinador para el usuario autenticado.

    Args:
        db (AsyncSession): Sesión activa de base de datos.
        user (FirebaseUserSchema): Usuario autenticado proveniente del guard.

    Returns:
        int: `id_coordinator` asociado al usuario.

    Raises:
        HTTPException: Si el usuario no tiene perfil de coordinador registrado.
    """
    stmt = (
        select(Coordinator.id_coordinator)
        .join(User, Coordinator.coordinator_id_user == User.id_user)
        .where(User.user_email == user.email)
    )
    result = await db.execute(stmt)
    coordinator_id = result.scalar_one_or_none()

    if coordinator_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"El usuario con correo {user.email} no cuenta con perfil de coordinador activo.",
        )
    return coordinator_id


def _build_calendar_create_dto(data: ActivityCreate) -> CalendarEventCreate:
    """Construye el DTO para registrar el evento en Google Calendar.

    Args:
        data (ActivityCreate): Datos de entrada de la actividad.

    Returns:
        CalendarEventCreate: DTO listo para consumir por CalendarService.
    """
    return CalendarEventCreate(
        summary=data.title,
        description=data.description,
        location=data.location,
        start_time=data.start_datetime,
        end_time=data.end_datetime,
        attendees=data.attendees,
    )


def _build_calendar_update_dto(data: ActivityUpdate) -> CalendarEventUpdate:
    """Construye el DTO para la actualización parcial de un evento en Google Calendar.

    Args:
        data (ActivityUpdate): Campos modificados de la actividad.

    Returns:
        CalendarEventUpdate: DTO con los campos que deben sincronizarse con Calendar.
    """
    return CalendarEventUpdate(
        summary=data.title,
        description=data.description,
        location=data.location,
        start_time=data.start_datetime,
        end_time=data.end_datetime,
        attendees=data.attendees,
    )


def _apply_updates_to_orm(activity: Activity, data: ActivityUpdate) -> None:
    """Aplica las modificaciones escalares a la entidad ORM Activity."""
    if data.start_datetime is not None:
        activity.activity_start_datetime = data.start_datetime
    if data.end_datetime is not None:
        activity.activity_end_datetime = data.end_datetime
    if data.activity_type is not None:
        activity.activity_type = data.activity_type
    if data.activity_hourly_payment is not None:
        activity.activity_hourly_payment = data.activity_hourly_payment

    end_dt = activity.activity_end_datetime
    now = datetime.now(end_dt.tzinfo) if end_dt.tzinfo else datetime.now()
    if activity.activity_status == ActivityStatus.FINISHED and end_dt > now:
        activity.activity_status = ActivityStatus.SCHEDULED


def _compute_effective_status(
    stored_status: ActivityStatus,
    end_datetime: datetime,
) -> ActivityStatus:
    """Calcula el estado efectivo de la actividad considerando su fecha de término."""
    if stored_status == ActivityStatus.CANCELLED:
        return ActivityStatus.CANCELLED

    now = datetime.now(end_datetime.tzinfo) if end_datetime.tzinfo else datetime.now()
    if now >= end_datetime:
        return ActivityStatus.FINISHED

    return ActivityStatus.SCHEDULED


def _build_activity_response(
    activity: Activity,
    calendar_event: CalendarEventResponse | None = None,
) -> ActivityResponse:
    """Combina los datos de la base de datos y Google Calendar en un DTO unificado."""
    coordinator_name, coordinator_email = None, None
    if activity.coordinator and activity.coordinator.user:
        user = activity.coordinator.user
        coordinator_name = f"{user.user_name} {user.user_lastname}".strip()
        coordinator_email = user.user_email

    has_valid_title = (
        calendar_event
        and calendar_event.summary
        and calendar_event.summary not in ("(Evento cancelado)", "(Sin título)")
    )
    title = (
        calendar_event.summary
        if has_valid_title and calendar_event
        else f"Actividad ({activity.activity_type.value})"
    )
    description = calendar_event.description if calendar_event else None
    location = calendar_event.location if calendar_event else None
    html_link = calendar_event.html_link if calendar_event else None
    attendees = calendar_event.attendees if calendar_event else []

    effective_status = _compute_effective_status(
        activity.activity_status,
        activity.activity_end_datetime,
    )

    return ActivityResponse(
        id_activity=activity.id_activity,
        title=title,
        description=description,
        location=location,
        start_datetime=activity.activity_start_datetime,
        end_datetime=activity.activity_end_datetime,
        activity_type=activity.activity_type,
        activity_status=effective_status,
        activity_hourly_payment=activity.activity_hourly_payment,
        id_coordinator=activity.activity_id_coordinator,
        coordinator_name=coordinator_name,
        coordinator_email=coordinator_email,
        html_link=html_link,
        attendees=attendees,
    )


def _build_activity_info(response: ActivityResponse) -> ActivityInfo:
    """Convierte la respuesta unificada en la ficha plana que usan los correos.

    Args:
        response (ActivityResponse): Actividad ya combinada con Google Calendar.

    Returns:
        ActivityInfo: Datos de la actividad para las notificaciones.
    """
    return ActivityInfo(
        title=response.title,
        activity_id=response.id_activity,
        description=response.description,
        location=response.location,
        activity_type=response.activity_type.value,
        start_datetime=response.start_datetime,
        end_datetime=response.end_datetime,
        hourly_payment=response.activity_hourly_payment,
        coordinator_name=response.coordinator_name,
        coordinator_email=response.coordinator_email,
    )


class ActivityService:
    """Servicio para orquestar la gestión híbrida de actividades de vinculación."""

    def __init__(
        self,
        db: AsyncSession,
        calendar_service: CalendarService,
        notification_service: NotificationService | None = None,
        recipients_provider: ActivityRecipientsProvider | None = None,
    ) -> None:
        """Inicializa el servicio con sesión de base de datos y cliente de calendario.

        Args:
            db (AsyncSession): Sesión asíncrona de base de datos.
            calendar_service (CalendarService): Cliente adaptador de Google Calendar.
            notification_service (NotificationService | None): Servicio de correos.
            recipients_provider (ActivityRecipientsProvider | None): Función que
                entrega los laborantes de una actividad.
        """
        self.db = db
        self.calendar_service = calendar_service
        self.repository = ActivityRepository(db)
        self.notification_service = notification_service
        self.recipients_provider = recipients_provider

    async def _get_recipients_safely(self, activity_id: str) -> list[RecipientInfo]:
        """Obtiene los destinatarios de una actividad sin propagar errores.

        Args:
            activity_id (str): Identificador de la actividad.

        Returns:
            list[RecipientInfo]: Destinatarios, o lista vacía si no hay proveedor
                o si este falla.
        """
        if self.recipients_provider is None:
            return []
        try:
            return await self.recipients_provider(activity_id)
        except Exception as exc:  # noqa: BLE001  # Un fallo del proveedor nunca debe romper la actualización
            logger.error(f"No se pudieron obtener los destinatarios: {exc}")
            return []

    async def create_activity(
        self,
        data: ActivityCreate,
        user: FirebaseUserSchema,
    ) -> ActivityResponse:
        """Crea una nueva actividad registrándola primero en Calendar y luego en PostgreSQL.

        Aplica la regla de negocio: si no se crea en Google Calendar, no se persiste en PostgreSQL.

        Args:
            data (ActivityCreate): Datos de la actividad a crear.
            user (FirebaseUserSchema): Coordinador autenticado que ejecuta la acción.

        Returns:
            ActivityResponse: Actividad creada combinando datos relacionales y de calendario.

        Raises:
            HTTPException: 502 si falla la creación en Google Calendar.
        """
        coordinator_id = await _resolve_coordinator_id(self.db, user)

        # 1. Crear primero el evento en Google Calendar
        calendar_dto = _build_calendar_create_dto(data)
        try:
            created_event = await asyncio.to_thread(
                self.calendar_service.create_event, calendar_dto
            )
        except (RuntimeError, ConnectionError, OSError) as exc:
            logger.error(f"Fallo al registrar evento en Google Calendar: {exc}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"No se pudo crear la actividad en Google Calendar debido a un problema de conexión o del servicio: {exc}",
            ) from exc

        # 2. Persistir en PostgreSQL usando el ID retornado por Google Calendar
        new_activity = Activity(
            id_activity=created_event.id,
            activity_start_datetime=data.start_datetime,
            activity_end_datetime=data.end_datetime,
            activity_type=data.activity_type,
            activity_status=ActivityStatus.SCHEDULED,
            activity_hourly_payment=data.activity_hourly_payment,
            activity_id_coordinator=coordinator_id,
        )

        try:
            saved_activity = await self.repository.create(new_activity)
            # Recargar con relaciones para la respuesta
            loaded = await self.repository.get_by_id(saved_activity.id_activity)
            return _build_activity_response(loaded or saved_activity, created_event)
        except (RuntimeError, ValueError, OSError) as exc:
            logger.error(
                f"Error al guardar la actividad en PostgreSQL tras crear en Calendar: {exc}"
            )
            # Intentar rollback de Calendar para evitar eventos huérfanos
            try:
                await asyncio.to_thread(
                    self.calendar_service.delete_event, created_event.id
                )
            except (RuntimeError, ValueError, OSError) as rollback_exc:
                logger.warning(
                    f"No se pudo compensar la creación en Calendar: {rollback_exc}"
                )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Fallo al persistir la actividad en base de datos.",
            ) from exc

    async def get_activity(self, activity_id: str) -> ActivityResponse:
        """Recupera el detalle de una actividad desde PostgreSQL enriquecida con Calendar.

        Args:
            activity_id (str): Identificador único de la actividad.

        Returns:
            ActivityResponse: Detalle de la actividad encontrada.

        Raises:
            HTTPException: 404 si la actividad no existe en la base de datos.
        """
        activity = await self.repository.get_by_id(activity_id)
        if not activity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La actividad con identificador '{activity_id}' no existe.",
            )

        calendar_event = None
        try:
            calendar_event = await asyncio.to_thread(
                self.calendar_service.get_event, activity_id
            )
            if (
                activity.activity_status != ActivityStatus.CANCELLED
                and calendar_event.status == "cancelled"
            ):
                activity = await self.repository.update_status(
                    activity, ActivityStatus.CANCELLED
                )
        except CalendarEventNotFoundError as exc:
            logger.warning(
                f"Evento {activity_id} no encontrado en Google Calendar (404), cancelando actividad: {exc}"
            )
            if activity.activity_status != ActivityStatus.CANCELLED:
                activity = await self.repository.update_status(
                    activity, ActivityStatus.CANCELLED
                )
        except (RuntimeError, ValueError, OSError) as exc:
            logger.warning(
                f"No se pudo recuperar metadata visual de Calendar para actividad {activity_id}: {exc}"
            )

        return _build_activity_response(activity, calendar_event)

    async def _load_calendar_events_map(
        self,
        time_min: datetime | None,
        time_max: datetime | None,
    ) -> dict[str, CalendarEventResponse]:
        """Carga y mapea eventos de Google Calendar por identificador único."""
        try:
            cal_res = await asyncio.to_thread(
                self.calendar_service.list_events,
                time_min=time_min,
                time_max=time_max,
                max_results=250,
                show_deleted=True,
            )
            return {e.id: e for e in cal_res.items}
        except (RuntimeError, ValueError, OSError) as exc:
            logger.warning(
                f"No se pudieron cargar eventos en lote desde Google Calendar: {exc}"
            )
            return {}

    async def list_activities(
        self,
        time_min: datetime | None = None,
        time_max: datetime | None = None,
        activity_type: ActivityType | None = None,
        activity_status: ActivityStatus | None = None,
        id_coordinator: int | None = None,
    ) -> ActivityListResponse:
        """Lista actividades registradas en PostgreSQL cruzándolas con Google Calendar."""
        activities = await self.repository.list_activities(
            time_min=time_min,
            time_max=time_max,
            activity_type=activity_type,
            activity_status=activity_status,
            id_coordinator=id_coordinator,
        )
        calendar_events_map = await self._load_calendar_events_map(time_min, time_max)

        cancelled_to_sync = [
            act.id_activity
            for act in activities
            if act.activity_status != ActivityStatus.CANCELLED
            and (ev := calendar_events_map.get(act.id_activity)) is not None
            and ev.status == "cancelled"
        ]
        if cancelled_to_sync:
            await self.repository.update_activities_status_batch(
                cancelled_to_sync, ActivityStatus.CANCELLED
            )
            cancelled_set = set(cancelled_to_sync)
            for act in activities:
                if act.id_activity in cancelled_set:
                    act.activity_status = ActivityStatus.CANCELLED

        items = [
            _build_activity_response(act, calendar_events_map.get(act.id_activity))
            for act in activities
            if not (
                act.activity_status == ActivityStatus.CANCELLED
                and activity_status != ActivityStatus.CANCELLED
            )
        ]
        return ActivityListResponse(items=items, total_count=len(items))

    async def update_activity(
        self,
        activity_id: str,
        data: ActivityUpdate,
    ) -> ActivityResponse:
        """Actualiza parcialmente una actividad tanto en Google Calendar como en PostgreSQL.

        Args:
            activity_id (str): Identificador de la actividad a modificar.
            data (ActivityUpdate): Campos a actualizar.

        Returns:
            ActivityResponse: Entidad modificada resultante.

        Raises:
            HTTPException: 404 si la actividad no existe, o 502 si Calendar rechaza la edición.
        """
        activity = await self.repository.get_by_id(activity_id)
        if not activity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La actividad con identificador '{activity_id}' no existe.",
            )

        if data.start_datetime is not None or data.end_datetime is not None:
            effective_start = (
                data.start_datetime
                if data.start_datetime is not None
                else activity.activity_start_datetime
            )
            effective_end = (
                data.end_datetime
                if data.end_datetime is not None
                else activity.activity_end_datetime
            )
            if ensure_santiago(effective_end) <= ensure_santiago(effective_start):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="La fecha/hora de término debe ser estrictamente posterior a la fecha/hora de inicio.",
                )

        # 1. Actualizar en Google Calendar si hay campos visuales/temporales enviados
        updated_calendar_event = None
        has_calendar_fields = any(
            val is not None
            for val in [
                data.title,
                data.description,
                data.location,
                data.start_datetime,
                data.end_datetime,
                data.attendees,
            ]
        )

        if has_calendar_fields:
            cal_update = _build_calendar_update_dto(data)
            try:
                updated_calendar_event = await asyncio.to_thread(
                    self.calendar_service.update_event,
                    event_id=activity_id,
                    event_data=cal_update,
                )
            except RuntimeError as exc:
                logger.error(f"Fallo al actualizar evento en Google Calendar: {exc}")
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Error al actualizar la actividad en Google Calendar: {exc}",
                ) from exc

        # 2. Actualizar en PostgreSQL (se guarda el horario previo, que luego se pierde)
        previous_start = activity.activity_start_datetime
        previous_end = activity.activity_end_datetime
        _apply_updates_to_orm(activity, data)
        updated_activity = await self.repository.update(activity)

        # Si no hubo llamada a Calendar para actualizar, obtener estado actual
        if updated_calendar_event is None:
            try:
                updated_calendar_event = await asyncio.to_thread(
                    self.calendar_service.get_event, activity_id
                )
            except (RuntimeError, ValueError, OSError) as _exc:
                pass

        response = _build_activity_response(updated_activity, updated_calendar_event)

        if (
            self.notification_service is not None
            and response.activity_status == ActivityStatus.SCHEDULED
            and (
                updated_activity.activity_start_datetime,
                updated_activity.activity_end_datetime,
            )
            != (previous_start, previous_end)
        ):
            try:
                recipients = await self._get_recipients_safely(activity_id)
                self.notification_service.notify_activity_rescheduled(
                    recipients,
                    ActivityRescheduledPayload(
                        activity=_build_activity_info(response),
                        previous_start=previous_start,
                        previous_end=previous_end,
                    ),
                )
            except Exception as exc:  # noqa: BLE001  # Un fallo de notificación nunca debe romper la actualización
                logger.error(f"No se pudo notificar el cambio de horario: {exc}")

        return response

    async def cancel_activity(self, activity_id: str) -> dict[str, str]:
        """Aplica la cancelación lógica en PostgreSQL y elimina el evento en Google Calendar.

        Protege las relaciones de convocatorias y respaldo de pago a laborantes en PostgreSQL.

        Args:
            activity_id (str): Identificador de la actividad.

        Returns:
            dict[str, str]: Mensaje confirmando la cancelación exitosa.

        Raises:
            HTTPException: 404 si la actividad no existe.
        """
        activity = await self.repository.get_by_id(activity_id)
        if not activity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La actividad con identificador '{activity_id}' no existe.",
            )

        # 1. Si la actividad sigue programada, capturar la ficha y los destinatarios
        # antes de borrar el evento (después ya no se pueden leer)
        skip_notification = (
            _compute_effective_status(
                activity.activity_status, activity.activity_end_datetime
            )
            != ActivityStatus.SCHEDULED
        )
        snapshot: ActivityInfo | None = None
        recipients: list[RecipientInfo] = []
        if not skip_notification and self.notification_service is not None:
            try:
                event = None
                try:
                    event = await asyncio.to_thread(
                        self.calendar_service.get_event, activity_id
                    )
                except Exception as exc:  # noqa: BLE001  # Cualquier fallo de Calendar (DNS, token) usa el respaldo; el correo se envía igual
                    logger.warning(
                        f"No se pudo leer el evento {activity_id} para la notificación: {exc}"
                    )
                snapshot = _build_activity_info(
                    _build_activity_response(activity, event)
                )
                recipients = await self._get_recipients_safely(activity_id)
            except Exception as exc:  # noqa: BLE001  # Un fallo de notificación nunca debe romper la cancelación
                logger.error(
                    f"No se pudo preparar la notificación de cancelación: {exc}"
                )
                snapshot = None

        # 2. Intentar eliminar en Google Calendar (no bloqueante si ya fue borrado)
        try:
            await asyncio.to_thread(self.calendar_service.delete_event, activity_id)
        except (RuntimeError, ValueError, OSError) as exc:
            logger.warning(
                f"Aviso: no se pudo eliminar el evento {activity_id} de Google Calendar (puede ya haber sido removido): {exc}"
            )

        # 3. Cancelación lógica en PostgreSQL (hace commit; si falla, no se notifica)
        await self.repository.update_status(activity, ActivityStatus.CANCELLED)

        # 4. Encolar los correos solo después del commit
        if snapshot is not None and recipients:
            try:
                self.notification_service.notify_activity_cancelled(
                    recipients, ActivityCancelledPayload(activity=snapshot)
                )
            except Exception as exc:  # noqa: BLE001  # Un fallo de notificación nunca debe romper la cancelación
                logger.error(f"No se pudo notificar la cancelación: {exc}")
        return {
            "status": "success",
            "message": f"Actividad {activity_id} cancelada exitosamente.",
        }
