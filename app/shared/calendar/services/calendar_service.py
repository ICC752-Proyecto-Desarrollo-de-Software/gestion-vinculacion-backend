"""Servicio de integración con la API REST de Google Calendar.
Permite autenticarse mediante cuenta de servicio (Google Service Account)
y realizar operaciones CRUD sobre eventos de calendario para la sincronización
automática de actividades programadas.
"""

import os
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from loguru import logger

from app.core.config import settings
from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
    CalendarWatchResponse,
)
from app.shared.time_utils import SANTIAGO_TZ, ensure_santiago

CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/calendar.events",
]

# Prefijo del bloque de participantes que se agrega a la descripción del evento
ATTENDEES_NOTE_PREFIX = "Participantes convocados:"

# Excepciones comunes de transporte y red
NETWORK_ERRORS = (ConnectionError, TimeoutError, OSError)


class CalendarEventNotFoundError(RuntimeError):
    """Excepción lanzada cuando un evento no existe en Google Calendar (HTTP 404)."""


def _is_domain_delegation_error(exc: HttpError) -> bool:
    """Evalúa si un error HTTP corresponde a la falta de Domain-Wide Delegation para invitar participantes.

    Args:
        exc (HttpError): Excepción capturada de la API de Google.

    Returns:
        bool: True si el error indica incapacidad de la Service Account para enviar invitaciones.
    """
    error_str = str(exc)
    return (
        "forbiddenForServiceAccounts" in error_str
        or "cannot invite attendees" in error_str
    )


def _apply_attendees_fallback(body: dict[str, Any], attendees: list[str]) -> None:
    """Adapta el payload del evento pasando los asistentes convocados a la descripción.

    Mutación segura para permitir la creación o edición de eventos cuando la Service Account
    no cuenta con permisos delegados para invitar directamente.

    Args:
        body (dict[str, Any]): Diccionario con los datos del evento a mutar.
        attendees (list[str]): Lista de direcciones de correo electrónico de los convocados.
    """
    body.pop("attendees", None)
    if attendees:
        attendees_note = f"\n\n{ATTENDEES_NOTE_PREFIX} {', '.join(attendees)}"
        current_desc = str(body.get("description") or "")
        body["description"] = f"{current_desc}{attendees_note}"


def _build_insert_event_body(event_data: CalendarEventCreate) -> dict[str, Any]:
    """Construye el payload de inserción para la API de Google Calendar.

    Args:
        event_data (CalendarEventCreate): Esquema con los datos requeridos para la actividad.

    Returns:
        dict[str, Any]: Estructura serializable que espera `client.events().insert`.
    """
    return {
        "summary": event_data.summary,
        "description": event_data.description,
        "location": event_data.location,
        "start": {
            "dateTime": event_data.start_time.isoformat(),
            "timeZone": event_data.time_zone,
        },
        "end": {
            "dateTime": event_data.end_time.isoformat(),
            "timeZone": event_data.time_zone,
        },
        "attendees": [{"email": email} for email in event_data.attendees],
    }


def _build_patch_event_body(
    event_data: CalendarEventUpdate,
    existing_event: dict[str, Any],
) -> dict[str, Any]:
    """Construye el payload de actualización parcial para la API de Google Calendar.

    Args:
        event_data (CalendarEventUpdate): Esquema con los campos actualizados.
        existing_event (dict[str, Any]): Estado actual del evento en Google Calendar para heredar zona horaria.

    Returns:
        dict[str, Any]: Estructura serializable que espera `client.events().patch`.
    """
    patch_body: dict[str, Any] = {}
    if event_data.summary is not None:
        patch_body["summary"] = event_data.summary
    if event_data.description is not None:
        patch_body["description"] = event_data.description
    if event_data.location is not None:
        patch_body["location"] = event_data.location

    time_zone = (
        event_data.time_zone
        or existing_event.get("start", {}).get("timeZone")
        or "America/Santiago"
    )

    if event_data.start_time is not None:
        patch_body["start"] = {
            "dateTime": event_data.start_time.isoformat(),
            "timeZone": time_zone,
        }
    if event_data.end_time is not None:
        patch_body["end"] = {
            "dateTime": event_data.end_time.isoformat(),
            "timeZone": time_zone,
        }
    if event_data.attendees is not None:
        patch_body["attendees"] = [{"email": email} for email in event_data.attendees]

    return patch_body


def _execute_with_retry(
    request_callable: Callable[[], Any],
    max_retries: int = 2,
    delay_seconds: float = 0.5,
) -> Any:
    """Ejecuta una petición a la API de Google con reintentos para fallos transitorios de red."""
    for attempt in range(max_retries + 1):
        try:
            return request_callable()
        except NETWORK_ERRORS as net_exc:
            if attempt < max_retries:
                logger.warning(
                    f"Fallo de conexión transitorio ({net_exc}). Reintentando {attempt + 1}/{max_retries}..."
                )
                time.sleep(delay_seconds * (attempt + 1))
            else:
                logger.error(
                    f"Error definitivo de conexión tras {max_retries} reintentos: {net_exc}"
                )
                raise RuntimeError(
                    f"Error de red o conexión al comunicarse con Google Calendar: {net_exc}"
                ) from net_exc


class CalendarService:
    """Clase de servicio para gestionar operaciones sobre Google Calendar API."""

    def __init__(self) -> None:
        self._service: Any = None

    def _resolve_credentials_path(self) -> str | None:
        """Determina la ruta del archivo de credenciales de Google Service Account.

        Prioriza GOOGLE_CALENDAR_CREDENTIALS_PATH si está definida; en caso
        contrario, recurre a FIREBASE_CREDENTIALS_PATH si existe.

        Returns:
            str | None: Ruta válida al archivo de credenciales, o None si no se encuentra.
        """
        if settings.GOOGLE_CALENDAR_CREDENTIALS_PATH and os.path.exists(
            settings.GOOGLE_CALENDAR_CREDENTIALS_PATH
        ):
            return settings.GOOGLE_CALENDAR_CREDENTIALS_PATH

        if settings.FIREBASE_CREDENTIALS_PATH and os.path.exists(
            settings.FIREBASE_CREDENTIALS_PATH
        ):
            return settings.FIREBASE_CREDENTIALS_PATH

        return None

    def get_client(self) -> Any:
        """Inicializa o retorna el cliente de Google Calendar como singleton.

        Returns:
            Any: Instancia del recurso de la API de Google Calendar v3.

        Raises:
            RuntimeError: Si no se configuran credenciales válidas o el archivo no existe.
        """
        if self._service is not None:
            return self._service

        cred_path = self._resolve_credentials_path()
        if not cred_path:
            logger.error(
                "No se encontraron credenciales válidas de Google Service Account para Google Calendar."
            )
            raise RuntimeError(
                "Credenciales de Google Calendar no configuradas o archivo inexistente."
            )

        try:
            credentials = service_account.Credentials.from_service_account_file(
                cred_path,
                scopes=CALENDAR_SCOPES,
            )
            self._service = build(
                "calendar",
                "v3",
                credentials=credentials,
                cache_discovery=False,
            )
            logger.info("Cliente de Google Calendar API inicializado exitosamente.")
            return self._service
        except Exception as exc:
            logger.error(f"Error al inicializar el cliente de Google Calendar: {exc}")
            raise RuntimeError("Fallo al conectar con Google Calendar API.") from exc

    def _get_calendar_id(self, calendar_id: str | None = None) -> str:
        """Determina el identificador de calendario a utilizar."""
        return calendar_id or settings.GOOGLE_CALENDAR_ID or "primary"

    def _parse_event_datetime(self, date_dict: dict[str, Any]) -> datetime:
        """Convierte una estructura de fecha/hora de Google Calendar a un objeto datetime.

        Garantiza que el valor retornado siempre sea timezone-aware en la zona de Santiago.
        """
        date_str = date_dict.get("dateTime") or date_dict.get("date")
        if not date_str:
            return datetime.now(SANTIAGO_TZ)
        return ensure_santiago(datetime.fromisoformat(date_str))

    def _format_event_response(
        self, raw_event: dict[str, Any]
    ) -> CalendarEventResponse:
        """Transforma la respuesta cruda de Google Calendar al esquema Pydantic CalendarEventResponse."""
        attendees = [
            item.get("email")
            for item in raw_event.get("attendees", [])
            if item.get("email")
        ]

        start_dt = self._parse_event_datetime(raw_event.get("start", {}))
        end_dt = self._parse_event_datetime(raw_event.get("end", {}))

        created_str = raw_event.get("created")
        created_at = datetime.fromisoformat(created_str) if created_str else None

        updated_str = raw_event.get("updated")
        updated_at = datetime.fromisoformat(updated_str) if updated_str else None

        time_zone = (
            raw_event.get("start", {}).get("timeZone")
            or raw_event.get("end", {}).get("timeZone")
            or "America/Santiago"
        )

        raw_summary = raw_event.get("summary")
        summary = (
            raw_summary.strip()
            if isinstance(raw_summary, str) and raw_summary.strip()
            else (
                "(Evento cancelado)"
                if raw_event.get("status") == "cancelled"
                else "(Sin título)"
            )
        )

        return CalendarEventResponse(
            id=raw_event["id"],
            summary=summary,
            description=raw_event.get("description"),
            location=raw_event.get("location"),
            start_time=start_dt,
            end_time=end_dt,
            attendees=attendees,
            time_zone=time_zone,
            html_link=raw_event.get("htmlLink"),
            status=raw_event.get("status", "confirmed"),
            created_at=created_at,
            updated_at=updated_at,
        )

    def list_events(
        self,
        calendar_id: str | None = None,
        time_min: datetime | None = None,
        time_max: datetime | None = None,
        max_results: int = 50,
        show_deleted: bool = False,
    ) -> CalendarEventListResponse:
        """Consulta y lista los eventos agendados en Google Calendar."""
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)
        params: dict[str, Any] = {
            "calendarId": target_calendar,
            "maxResults": max_results,
            "singleEvents": True,
        }
        if show_deleted:
            params["showDeleted"] = True
        else:
            params["orderBy"] = "startTime"

        if time_min:
            params["timeMin"] = time_min.isoformat()
        if time_max:
            params["timeMax"] = time_max.isoformat()

        try:
            events_result = _execute_with_retry(
                lambda: client.events().list(**params).execute()
            )
            items = events_result.get("items", [])
            parsed_items = [self._format_event_response(e) for e in items]
            return CalendarEventListResponse(
                items=parsed_items, total_count=len(parsed_items)
            )
        except HttpError as exc:
            logger.error(f"Error de Google Calendar API al listar eventos: {exc}")
            raise RuntimeError(
                f"Error al consultar Google Calendar: {exc.reason}"
            ) from exc

    def get_event(
        self,
        event_id: str,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Obtiene el detalle de un evento específico por su ID.

        Args:
            event_id: Identificador único del evento en Google Calendar.
            calendar_id: ID del calendario objetivo.

        Returns:
            CalendarEventResponse: Detalle estructurado del evento.
        """
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)

        try:
            raw_event = _execute_with_retry(
                lambda: (
                    client.events()
                    .get(calendarId=target_calendar, eventId=event_id)
                    .execute()
                )
            )
            return self._format_event_response(raw_event)
        except HttpError as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code is None and hasattr(exc, "resp"):
                status_code = getattr(exc.resp, "status", None)
            if status_code == 404:
                logger.warning(
                    f"Evento {event_id} no encontrado en Google Calendar (404)."
                )
                raise CalendarEventNotFoundError(
                    f"Evento {event_id} no encontrado en Google Calendar."
                ) from exc
            logger.error(f"Error al obtener el evento {event_id}: {exc}")
            raise RuntimeError(
                f"Error al obtener evento de calendario: {exc.reason}"
            ) from exc

    def create_event(
        self,
        event_data: CalendarEventCreate,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Crea un nuevo evento en Google Calendar asociado a una actividad programada.

        Args:
            event_data: Esquema con los datos requeridos para la actividad.
            calendar_id: ID del calendario destino.

        Returns:
            CalendarEventResponse: Evento creado con ID y enlace directo.
        """
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)
        body = _build_insert_event_body(event_data)

        try:
            req = client.events().insert(
                calendarId=target_calendar,
                body=body,
                sendUpdates="all" if event_data.attendees else "none",
            )
            created_event = _execute_with_retry(req.execute)
        except HttpError as exc:
            if _is_domain_delegation_error(exc):
                logger.warning(
                    "Service Account sin Domain-Wide Delegation: registrando participantes en la descripción."
                )
                _apply_attendees_fallback(body, event_data.attendees)

                try:
                    retry_req = client.events().insert(
                        calendarId=target_calendar,
                        body=body,
                        sendUpdates="none",
                    )
                    created_event = _execute_with_retry(retry_req.execute)
                except HttpError as retry_exc:
                    logger.error(
                        f"Error al crear evento en Google Calendar tras fallback: {retry_exc}"
                    )
                    raise RuntimeError(
                        f"Error al crear evento en Google Calendar: {retry_exc.reason}"
                    ) from retry_exc
            else:
                logger.error(f"Error al crear evento en Google Calendar: {exc}")
                raise RuntimeError(
                    f"Error al crear evento en Google Calendar: {exc.reason}"
                ) from exc

        logger.info(
            f"Evento creado exitosamente en Google Calendar con ID: {created_event.get('id')}"
        )
        return self._format_event_response(created_event)

    def update_event(
        self,
        event_id: str,
        event_data: CalendarEventUpdate,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Actualiza parcialmente los datos de un evento en Google Calendar.

        Args:
            event_id: ID del evento a modificar.
            event_data: Campos a actualizar (fecha, hora, lugar, asistentes).
            calendar_id: ID del calendario destino.

        Returns:
            CalendarEventResponse: Evento modificado.
        """
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)

        try:
            existing = (
                client.events()
                .get(calendarId=target_calendar, eventId=event_id)
                .execute()
            )
        except HttpError as exc:
            logger.error(f"No se encontró el evento {event_id} para actualizar: {exc}")
            raise RuntimeError(
                f"Evento no encontrado en Google Calendar: {exc.reason}"
            ) from exc

        patch_body = _build_patch_event_body(event_data, existing)

        try:
            req = client.events().patch(
                calendarId=target_calendar,
                eventId=event_id,
                body=patch_body,
                sendUpdates="all" if event_data.attendees else "none",
            )
            updated_event = _execute_with_retry(req.execute)
        except HttpError as exc:
            if _is_domain_delegation_error(exc):
                logger.warning(
                    "Service Account sin Domain-Wide Delegation: actualizando participantes en descripción."
                )
                _apply_attendees_fallback(patch_body, event_data.attendees or [])

                try:
                    retry_req = client.events().patch(
                        calendarId=target_calendar,
                        eventId=event_id,
                        body=patch_body,
                        sendUpdates="none",
                    )
                    updated_event = _execute_with_retry(retry_req.execute)
                except HttpError as retry_exc:
                    logger.error(
                        f"Error al actualizar evento {event_id} tras fallback: {retry_exc}"
                    )
                    raise RuntimeError(
                        f"Error al actualizar evento en Google Calendar: {retry_exc.reason}"
                    ) from retry_exc
            else:
                logger.error(
                    f"Error al actualizar evento {event_id} en Google Calendar: {exc}"
                )
                raise RuntimeError(
                    f"Error al actualizar evento en Google Calendar: {exc.reason}"
                ) from exc

        logger.info(f"Evento {event_id} actualizado exitosamente en Google Calendar.")
        return self._format_event_response(updated_event)

    def delete_event(
        self,
        event_id: str,
        calendar_id: str | None = None,
    ) -> bool:
        """Elimina o cancela un evento en Google Calendar.

        Args:
            event_id: Identificador único del evento a eliminar.
            calendar_id: ID del calendario destino.

        Returns:
            bool: True si la eliminación fue exitosa.
        """
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)

        try:
            _execute_with_retry(
                lambda: (
                    client.events()
                    .delete(
                        calendarId=target_calendar,
                        eventId=event_id,
                        sendUpdates="all",
                    )
                    .execute()
                )
            )
            logger.info(f"Evento {event_id} eliminado exitosamente de Google Calendar.")
            return True
        except HttpError as exc:
            logger.error(
                f"Error al eliminar evento {event_id} en Google Calendar: {exc}"
            )
            raise RuntimeError(
                f"Error al eliminar evento de Google Calendar: {exc.reason}"
            ) from exc

    def watch_events(
        self,
        callback_url: str,
        token: str,
        channel_id: str | None = None,
        calendar_id: str | None = None,
    ) -> CalendarWatchResponse:
        """Inicia una suscripción a notificaciones push (webhooks) en Google Calendar.

        Args:
            callback_url: URL HTTPS pública a la que Google enviará las notificaciones.
            token: Token de verificación compartido para validar la autenticidad del webhook.
            channel_id: Identificador único del canal (opcional, genera UUID si es None).
            calendar_id: ID del calendario objetivo (opcional).

        Returns:
            CalendarWatchResponse: Detalles del canal registrado (channel_id, resource_id, expiration).

        Raises:
            RuntimeError: Si la API de Google Calendar rechaza la suscripción.
        """
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)
        cid = channel_id or str(uuid.uuid4())

        body = {
            "id": cid,
            "type": "web_hook",
            "address": callback_url,
            "token": token,
        }

        try:
            res = client.events().watch(calendarId=target_calendar, body=body).execute()
            logger.info(
                f"Canal de watch {cid} registrado exitosamente para calendario {target_calendar}."
            )
            return CalendarWatchResponse(
                channel_id=res["id"],
                resource_id=res["resourceId"],
                expiration=str(res.get("expiration"))
                if res.get("expiration")
                else None,
            )
        except HttpError as exc:
            logger.error(f"Error al registrar watch en Google Calendar: {exc}")
            raise RuntimeError(
                f"Error al suscribir notificaciones en Google Calendar: {exc.reason}"
            ) from exc

    def stop_watch(self, channel_id: str, resource_id: str) -> bool:
        """Detiene una suscripción activa a notificaciones push de Google Calendar.

        Args:
            channel_id: Identificador único del canal registrado.
            resource_id: Identificador del recurso retornado al registrar el canal.

        Returns:
            bool: True si la cancelación fue exitosa.

        Raises:
            RuntimeError: Si la API de Google Calendar falla al detener el canal.
        """
        client = self.get_client()
        body = {
            "id": channel_id,
            "resourceId": resource_id,
        }
        try:
            client.channels().stop(body=body).execute()
            logger.info(f"Canal {channel_id} detenido exitosamente en Google Calendar.")
            return True
        except HttpError as exc:
            logger.error(f"Error al detener canal {channel_id}: {exc}")
            raise RuntimeError(
                f"Error al detener notificaciones en Google Calendar: {exc.reason}"
            ) from exc

    def list_events_incremental(
        self,
        sync_token: str | None = None,
        calendar_id: str | None = None,
        show_deleted: bool = True,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Consulta eventos modificados incrementalmente usando syncToken de Google Calendar.

        Itera exhaustivamente sobre todas las páginas (nextPageToken) acumulando eventos
        y retorna la lista completa junto con el nextSyncToken final.
        En caso de que el syncToken haya expirado o sea inválido (HTTP 410 Gone),
        inicia una sincronización completa limpia automáticamente.

        Args:
            sync_token: Token de sincronización previo (si es None, lista los eventos actuales).
            calendar_id: ID del calendario objetivo.
            show_deleted: Indica si se deben incluir eventos cancelados o eliminados.

        Returns:
            tuple[list[dict[str, Any]], str | None]: Lista de diccionarios de eventos y el nextSyncToken.

        Raises:
            RuntimeError: Si la consulta a Google Calendar falla.
        """
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)
        params: dict[str, Any] = {
            "calendarId": target_calendar,
            "singleEvents": True,
            "showDeleted": show_deleted,
        }
        if sync_token:
            params["syncToken"] = sync_token

        all_items: list[dict[str, Any]] = []
        page_token: str | None = None
        next_sync_token: str | None = None

        while True:
            if page_token:
                params["pageToken"] = page_token
            else:
                params.pop("pageToken", None)

            try:
                events_result = client.events().list(**params).execute()
            except HttpError as exc:
                is_410 = (
                    getattr(getattr(exc, "resp", None), "status", None) in (410, "410")
                    or getattr(exc, "status_code", None) == 410
                )
                if sync_token and is_410:
                    logger.warning(
                        "Sync token invalidado o expirado (HTTP 410 Gone). Reiniciando sincronización completa..."
                    )
                    return self.list_events_incremental(
                        sync_token=None,
                        calendar_id=calendar_id,
                        show_deleted=show_deleted,
                    )
                logger.error(f"Error al listar eventos incrementalmente: {exc}")
                raise RuntimeError(
                    f"Error al consultar cambios en Google Calendar: {exc.reason}"
                ) from exc

            items = events_result.get("items", [])
            if items:
                all_items.extend(items)

            page_token = events_result.get("nextPageToken")
            if not page_token:
                next_sync_token = events_result.get("nextSyncToken")
                break

        return all_items, next_sync_token


_service_instance = CalendarService()


def get_calendar_service() -> CalendarService:
    """Proveedor singleton de la instancia de CalendarService para inyección de dependencias."""
    return _service_instance
