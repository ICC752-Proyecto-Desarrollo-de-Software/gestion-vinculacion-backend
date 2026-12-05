"""Operaciones de bajo nivel contra los recursos de la API de Google Calendar.

Encapsula la ejecución de consultas, mutaciones, canales watch y paginación
incremental sobre el cliente `Resource` ya autenticado, traduciendo errores HTTP
a excepciones de dominio de calendario.
"""

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from googleapiclient.errors import HttpError
from loguru import logger

from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarWatchResponse,
)
from app.shared.calendar.services.calendar_transport import (
    CalendarEventNotFoundError,
    CalendarPaginationLimitError,
    CalendarUnavailableError,
    _execute_once,
    _execute_with_retry,
    _extract_http_status,
    format_event_response,
)


def list_calendar_events(
    client: Any,
    target_calendar: str,
    *,
    time_min: datetime | None = None,
    time_max: datetime | None = None,
    max_results: int = 50,
    show_deleted: bool = False,
) -> CalendarEventListResponse:
    """Consulta y formatea la lista de eventos agendados en Google Calendar."""
    params: dict[str, Any] = {
        "calendarId": target_calendar,
        "maxResults": max_results,
        "singleEvents": True,
    }
    params["showDeleted" if show_deleted else "orderBy"] = (
        True if show_deleted else "startTime"
    )
    if time_min:
        params["timeMin"] = time_min.isoformat()
    if time_max:
        params["timeMax"] = time_max.isoformat()

    try:
        events_result = _execute_with_retry(
            lambda: client.events().list(**params).execute()
        )
        parsed = [format_event_response(e) for e in events_result.get("items", [])]
        return CalendarEventListResponse(items=parsed, total_count=len(parsed))
    except HttpError as exc:
        logger.error(f"Error de Google Calendar API al listar eventos: {exc}")
        raise CalendarUnavailableError(
            f"Error al consultar Google Calendar: {exc.reason}"
        ) from exc


def get_calendar_event(
    client: Any, target_calendar: str, event_id: str
) -> CalendarEventResponse:
    """Obtiene el detalle de un evento específico por su ID."""
    try:
        raw_event = _execute_with_retry(
            lambda: (
                client.events()
                .get(calendarId=target_calendar, eventId=event_id)
                .execute()
            )
        )
        return format_event_response(raw_event)
    except HttpError as exc:
        if _extract_http_status(exc) == 404:
            logger.warning(f"Evento {event_id} no encontrado en Google Calendar (404).")
            raise CalendarEventNotFoundError(
                f"Evento {event_id} no encontrado en Google Calendar."
            ) from exc
        logger.error(f"Error al obtener el evento {event_id}: {exc}")
        raise CalendarUnavailableError(
            f"Error al obtener evento de calendario: {exc.reason}"
        ) from exc


def fetch_existing_calendar_event(
    client: Any, target_calendar: str, event_id: str
) -> dict[str, Any]:
    """Obtiene el evento crudo actual distinguiendo 404 de fallos upstream."""
    try:
        return _execute_with_retry(
            lambda: (
                client.events()
                .get(calendarId=target_calendar, eventId=event_id)
                .execute()
            )
        )
    except HttpError as exc:
        if _extract_http_status(exc) == 404:
            logger.warning(f"Evento {event_id} no encontrado en Google Calendar (404).")
            raise CalendarEventNotFoundError(
                f"Evento {event_id} no encontrado en Google Calendar: {exc.reason}"
            ) from exc
        logger.error(f"Error al consultar el evento {event_id} para actualizar: {exc}")
        raise CalendarUnavailableError(
            f"Error al consultar evento en Google Calendar: {exc.reason}"
        ) from exc


def delete_calendar_event(client: Any, target_calendar: str, event_id: str) -> bool:
    """Elimina o cancela un evento en Google Calendar."""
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
        logger.error(f"Error al eliminar evento {event_id} en Google Calendar: {exc}")
        raise CalendarUnavailableError(
            f"Error al eliminar evento de Google Calendar: {exc.reason}"
        ) from exc


def watch_calendar_events(
    client: Any,
    target_calendar: str,
    callback_url: str,
    token: str,
    channel_id: str | None = None,
) -> CalendarWatchResponse:
    """Registra una suscripción a notificaciones push (webhooks) en Google Calendar."""
    cid = channel_id or str(uuid.uuid4())
    body = {
        "id": cid,
        "type": "web_hook",
        "address": callback_url,
        "token": token,
    }
    try:
        res = _execute_once(
            lambda: (
                client.events().watch(calendarId=target_calendar, body=body).execute()
            )
        )
        logger.info(
            f"Canal de watch {cid} registrado exitosamente para calendario {target_calendar}."
        )
        expiration = res.get("expiration")
        return CalendarWatchResponse(
            channel_id=res["id"],
            resource_id=res["resourceId"],
            expiration=str(expiration) if expiration else None,
        )
    except HttpError as exc:
        logger.error(f"Error al registrar watch en Google Calendar: {exc}")
        raise CalendarUnavailableError(
            f"Error al suscribir notificaciones en Google Calendar: {exc.reason}"
        ) from exc


def stop_calendar_watch(client: Any, channel_id: str, resource_id: str) -> bool:
    """Detiene una suscripción activa a notificaciones push de Google Calendar."""
    body = {"id": channel_id, "resourceId": resource_id}
    try:
        _execute_with_retry(lambda: client.channels().stop(body=body).execute())
        logger.info(f"Canal {channel_id} detenido exitosamente en Google Calendar.")
        return True
    except HttpError as exc:
        logger.error(f"Error al detener canal {channel_id}: {exc}")
        raise CalendarUnavailableError(
            f"Error al detener notificaciones en Google Calendar: {exc.reason}"
        ) from exc


def build_incremental_params(
    target_calendar: str,
    sync_token: str | None,
    show_deleted: bool,
) -> dict[str, Any]:
    """Construye los parámetros iniciales de consulta incremental."""
    params: dict[str, Any] = {
        "calendarId": target_calendar,
        "singleEvents": True,
        "showDeleted": show_deleted,
    }
    if sync_token:
        params["syncToken"] = sync_token
    return params


def collect_incremental_pages(
    fetch_page: Callable[[dict[str, Any]], dict[str, Any]],
    params: dict[str, Any],
    max_pages: int,
) -> tuple[list[dict[str, Any]], str | None]:
    """Itera sobre las páginas incrementales hasta completar o alcanzar max_pages.

    Raises:
        CalendarPaginationLimitError: Si se agota ``max_pages`` con ``nextPageToken`` aún pendiente.
    """
    all_items: list[dict[str, Any]] = []
    page_token: str | None = None
    for _ in range(max_pages):
        if page_token:
            params["pageToken"] = page_token
        else:
            params.pop("pageToken", None)
        events_result = fetch_page(params)
        items = events_result.get("items", [])
        if items:
            all_items.extend(items)
        page_token = events_result.get("nextPageToken")
        if not page_token:
            return all_items, events_result.get("nextSyncToken")

    logger.error(
        f"Sincronización incremental alcanzó el límite de {max_pages} páginas con resultados pendientes."
    )
    raise CalendarPaginationLimitError(
        f"La sincronización incremental excedió el límite de {max_pages} páginas con resultados pendientes."
    )
