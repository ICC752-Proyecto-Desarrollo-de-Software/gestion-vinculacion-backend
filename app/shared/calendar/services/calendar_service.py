"""Servicio de integración con la API REST de Google Calendar.

Permite autenticarse mediante cuenta de servicio (Google Service Account)
y realizar operaciones CRUD, watch y sincronización incremental de eventos.
"""

import json
import os
import threading
import time  # noqa: F401
from datetime import datetime
from typing import Any

import httplib2
from google.oauth2 import service_account
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.discovery import build, build_from_document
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
from app.shared.calendar.services.calendar_operations import (
    build_incremental_params,
    collect_incremental_pages,
    delete_calendar_event,
    fetch_existing_calendar_event,
    get_calendar_event,
    list_calendar_events,
    stop_calendar_watch,
    watch_calendar_events,
)
from app.shared.calendar.services.calendar_transport import (
    ATTENDEES_NOTE_PREFIX,  # noqa: F401
    NETWORK_ERRORS,  # noqa: F401
    CalendarError,  # noqa: F401
    CalendarEventNotFoundError,  # noqa: F401
    CalendarPaginationLimitError,  # noqa: F401
    CalendarTimeoutError,  # noqa: F401
    CalendarUnavailableError,
    _apply_attendees_fallback,  # noqa: F401
    _build_insert_event_body,
    _build_patch_event_body,
    _execute_once,  # noqa: F401
    _execute_with_retry,
    _extract_http_status,
    _is_domain_delegation_error,  # noqa: F401
    _raise_mapped_network_error,  # noqa: F401
    execute_with_delegation_fallback,
    format_event_response,
    parse_event_datetime_dict,
)

CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/calendar.events",
]


class CalendarService:
    """Clase de servicio thread-safe para gestionar operaciones sobre Google Calendar API."""

    def __init__(self) -> None:
        self._service: Any = None
        self._thread_local = threading.local()
        self._refresh_lock = threading.Lock()
        self._discovery_lock = threading.Lock()
        self._discovery_doc: str | None = None
        self._credentials: Any = None

    def _resolve_credentials_path(self) -> str | None:
        """Determina la ruta del archivo de credenciales de Google Service Account."""
        for path in (
            settings.GOOGLE_CALENDAR_CREDENTIALS_PATH,
            settings.FIREBASE_CREDENTIALS_PATH,
        ):
            if path and os.path.exists(path):
                return path
        return None

    def _get_or_create_credentials(self, cred_path: str) -> Any:
        """Carga las credenciales de Service Account y protege su método refresh con Lock."""
        with self._refresh_lock:
            if self._credentials is not None:
                return self._credentials

            credentials = service_account.Credentials.from_service_account_file(
                cred_path,
                scopes=CALENDAR_SCOPES,
            )
            original_refresh = credentials.refresh
            refresh_lock = self._refresh_lock

            def _locked_refresh(request: Any) -> Any:
                with refresh_lock:
                    return original_refresh(request)

            credentials.refresh = _locked_refresh  # type: ignore[method-assign]
            self._credentials = credentials
            return self._credentials

    def _build_thread_client(self, cred_path: str) -> Any:
        """Construye un Resource aislado para el hilo actual con timeout explícito."""
        credentials = self._get_or_create_credentials(cred_path)
        http = AuthorizedHttp(
            credentials,
            http=httplib2.Http(timeout=settings.GOOGLE_CALENDAR_TIMEOUT),
        )
        with self._discovery_lock:
            if self._discovery_doc is not None:
                return build_from_document(self._discovery_doc, http=http)

            resource = build("calendar", "v3", http=http, cache_discovery=False)
            root_desc = getattr(resource, "_rootDesc", None)
            if isinstance(root_desc, dict):
                self._discovery_doc = json.dumps(root_desc)
            return resource

    def get_client(self) -> Any:
        """Inicializa o retorna el cliente de Google Calendar aislado para el hilo actual.

        Raises:
            CalendarUnavailableError: Si no hay credenciales válidas o falla la inicialización del cliente.
        """
        if self._service is not None:
            return self._service

        thread_service = getattr(self._thread_local, "service", None)
        if thread_service is not None:
            return thread_service

        cred_path = self._resolve_credentials_path()
        if not cred_path:
            logger.error(
                "No se encontraron credenciales válidas de Google Service Account para Google Calendar."
            )
            raise CalendarUnavailableError(
                "Credenciales de Google Calendar no configuradas o archivo inexistente."
            )

        try:
            resource = self._build_thread_client(cred_path)
            self._thread_local.service = resource
            logger.info(
                "Cliente de Google Calendar API inicializado para el hilo actual."
            )
            return resource
        except Exception as exc:
            logger.error(f"Error al inicializar el cliente de Google Calendar: {exc}")
            raise CalendarUnavailableError(
                "Fallo al conectar con Google Calendar API."
            ) from exc

    def _get_calendar_id(self, calendar_id: str | None = None) -> str:
        """Determina el identificador de calendario a utilizar."""
        return calendar_id or settings.GOOGLE_CALENDAR_ID or "primary"

    def _parse_event_datetime(self, date_dict: dict[str, Any]) -> datetime:
        """Convierte una estructura de fecha/hora de Google Calendar a datetime."""
        return parse_event_datetime_dict(date_dict)

    def _format_event_response(
        self, raw_event: dict[str, Any]
    ) -> CalendarEventResponse:
        """Transforma la respuesta cruda de Google Calendar al esquema CalendarEventResponse."""
        return format_event_response(raw_event)

    def list_events(
        self,
        calendar_id: str | None = None,
        time_min: datetime | None = None,
        time_max: datetime | None = None,
        max_results: int = 50,
        show_deleted: bool = False,
    ) -> CalendarEventListResponse:
        """Consulta y lista los eventos agendados en Google Calendar."""
        return list_calendar_events(
            self.get_client(),
            self._get_calendar_id(calendar_id),
            time_min=time_min,
            time_max=time_max,
            max_results=max_results,
            show_deleted=show_deleted,
        )

    def get_event(
        self,
        event_id: str,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Obtiene el detalle de un evento específico por su ID."""
        return get_calendar_event(
            self.get_client(), self._get_calendar_id(calendar_id), event_id
        )

    def _insert_event_with_fallback(
        self,
        client: Any,
        target_calendar: str,
        body: dict[str, Any],
        attendees: list[str],
    ) -> dict[str, Any]:
        """Inserta un evento sin reintentos de timeout y aplica fallback si falta delegación."""
        return execute_with_delegation_fallback(
            lambda payload, send_updates: (
                client.events()
                .insert(
                    calendarId=target_calendar,
                    body=payload,
                    sendUpdates=send_updates,
                )
                .execute()
            ),
            body,
            attendees,
            "crear evento",
        )

    def create_event(
        self,
        event_data: CalendarEventCreate,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Crea un nuevo evento en Google Calendar asociado a una actividad programada."""
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)
        body = _build_insert_event_body(event_data)
        created_event = self._insert_event_with_fallback(
            client, target_calendar, body, event_data.attendees
        )
        logger.info(
            f"Evento creado exitosamente en Google Calendar con ID: {created_event.get('id')}"
        )
        return self._format_event_response(created_event)

    def _fetch_existing_event(
        self, client: Any, target_calendar: str, event_id: str
    ) -> dict[str, Any]:
        """Obtiene el evento actual en Google Calendar distinguiendo 404 de fallos upstream."""
        return fetch_existing_calendar_event(client, target_calendar, event_id)

    def _patch_event_with_fallback(
        self,
        client: Any,
        target_calendar: str,
        event_id: str,
        patch_body: dict[str, Any],
        attendees: list[str] | None,
    ) -> dict[str, Any]:
        """Aplica patch al evento sin reintentos de timeout y con fallback de delegación."""
        return execute_with_delegation_fallback(
            lambda payload, send_updates: (
                client.events()
                .patch(
                    calendarId=target_calendar,
                    eventId=event_id,
                    body=payload,
                    sendUpdates=send_updates,
                )
                .execute()
            ),
            patch_body,
            attendees or [],
            f"actualizar evento {event_id}",
        )

    def update_event(
        self,
        event_id: str,
        event_data: CalendarEventUpdate,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Actualiza parcialmente los datos de un evento en Google Calendar."""
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)
        existing = self._fetch_existing_event(client, target_calendar, event_id)
        patch_body = _build_patch_event_body(event_data, existing)
        updated_event = self._patch_event_with_fallback(
            client, target_calendar, event_id, patch_body, event_data.attendees
        )
        logger.info(f"Evento {event_id} actualizado exitosamente en Google Calendar.")
        return self._format_event_response(updated_event)

    def delete_event(
        self,
        event_id: str,
        calendar_id: str | None = None,
    ) -> bool:
        """Elimina o cancela un evento en Google Calendar."""
        return delete_calendar_event(
            self.get_client(), self._get_calendar_id(calendar_id), event_id
        )

    def watch_events(
        self,
        callback_url: str,
        token: str,
        channel_id: str | None = None,
        calendar_id: str | None = None,
    ) -> CalendarWatchResponse:
        """Inicia una suscripción a notificaciones push (webhooks) en Google Calendar.

        Raises:
            CalendarTimeoutError: Si la petición excede el tiempo de espera.
            CalendarUnavailableError: Si falla la conexión o Google Calendar rechaza la suscripción.
        """
        return watch_calendar_events(
            self.get_client(),
            self._get_calendar_id(calendar_id),
            callback_url,
            token,
            channel_id=channel_id,
        )

    def stop_watch(self, channel_id: str, resource_id: str) -> bool:
        """Detiene una suscripción activa a notificaciones push de Google Calendar."""
        return stop_calendar_watch(self.get_client(), channel_id, resource_id)

    def _fetch_incremental_page(
        self, client: Any, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Ejecuta una página de consulta incremental con reintentos seguros."""
        return _execute_with_retry(lambda: client.events().list(**params).execute())

    def list_events_incremental(
        self,
        sync_token: str | None = None,
        calendar_id: str | None = None,
        show_deleted: bool = True,
        max_pages: int = 50,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Consulta eventos modificados incrementalmente usando syncToken de Google Calendar."""
        client = self.get_client()
        target_calendar = self._get_calendar_id(calendar_id)
        params = build_incremental_params(target_calendar, sync_token, show_deleted)
        try:
            return collect_incremental_pages(
                lambda page_params: self._fetch_incremental_page(client, page_params),
                params,
                max_pages,
            )
        except HttpError as exc:
            if sync_token and _extract_http_status(exc) == 410:
                logger.warning(
                    "Sync token invalidado o expirado (HTTP 410 Gone). Reiniciando sincronización completa..."
                )
                return self.list_events_incremental(
                    sync_token=None,
                    calendar_id=calendar_id,
                    show_deleted=show_deleted,
                    max_pages=max_pages,
                )
            logger.error(f"Error al listar eventos incrementalmente: {exc}")
            raise CalendarUnavailableError(
                f"Error al consultar cambios en Google Calendar: {exc.reason}"
            ) from exc


_service_instance = CalendarService()


def get_calendar_service() -> CalendarService:
    """Proveedor singleton de la instancia de CalendarService para inyección de dependencias."""
    return _service_instance
