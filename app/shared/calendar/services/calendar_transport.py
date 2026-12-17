"""Utilidades de transporte, resiliencia y serialización para Google Calendar API.

Centraliza la jerarquía de excepciones de calendario, el mapeo de errores HTTP
y de red, la ejecución idempotente con reintentos y la construcción/mapeo de
cuerpos de eventos y respuestas.
"""

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httplib2
from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError
from loguru import logger

from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventResponse,
    CalendarEventUpdate,
)
from app.shared.time_utils import SANTIAGO_TZ, ensure_santiago

# Prefijo del bloque de participantes que se agrega a la descripción del evento
ATTENDEES_NOTE_PREFIX = "Participantes convocados:"

# Excepciones comunes de transporte, red y autenticación de Google
NETWORK_ERRORS = (
    ConnectionError,
    TimeoutError,
    OSError,
    httplib2.HttpLib2Error,
    GoogleAuthError,
)


class CalendarError(RuntimeError):
    """Excepción base para errores de integración con Google Calendar."""


class CalendarEventNotFoundError(CalendarError):
    """Excepción lanzada cuando un evento no existe en Google Calendar (HTTP 404)."""


class CalendarTimeoutError(CalendarError):
    """Excepción lanzada cuando la comunicación con Google Calendar excede el timeout."""


class CalendarUnavailableError(CalendarError):
    """Excepción lanzada cuando el servicio de Google Calendar no está disponible por red o upstream."""


class CalendarPaginationLimitError(CalendarError):
    """Excepción lanzada cuando la sincronización incremental excede el límite máximo de páginas."""


def _extract_http_status(exc: HttpError) -> int | None:
    """Extrae el código de estado HTTP numérico desde un HttpError."""
    raw_status = getattr(exc, "status_code", None)
    if raw_status is None and hasattr(exc, "resp"):
        raw_status = getattr(exc.resp, "status", None)
    if isinstance(raw_status, bool) or not isinstance(raw_status, (int, str)):
        return None
    try:
        return int(raw_status)
    except ValueError:
        return None


def _raise_mapped_network_error(net_exc: Exception) -> None:
    """Traduce una excepción de red o timeout a una excepción tipada de Calendar."""
    if isinstance(net_exc, TimeoutError):
        raise CalendarTimeoutError(
            f"Timeout al comunicarse con Google Calendar: {net_exc}"
        ) from net_exc
    raise CalendarUnavailableError(
        f"Error de red o conexión al comunicarse con Google Calendar: {net_exc}"
    ) from net_exc


def _is_domain_delegation_error(exc: HttpError) -> bool:
    """Evalúa si un error HTTP corresponde a la falta de Domain-Wide Delegation."""
    error_str = str(exc)
    return (
        "forbiddenForServiceAccounts" in error_str
        or "cannot invite attendees" in error_str
    )


def _apply_attendees_fallback(body: dict[str, Any], attendees: list[str]) -> None:
    """Pasa los asistentes convocados a la descripción cuando falta delegación."""
    body.pop("attendees", None)
    if attendees:
        attendees_note = f"\n\n{ATTENDEES_NOTE_PREFIX} {', '.join(attendees)}"
        current_desc = str(body.get("description") or "")
        body["description"] = f"{current_desc}{attendees_note}"


def _build_insert_event_body(event_data: CalendarEventCreate) -> dict[str, Any]:
    """Construye el payload de inserción para la API de Google Calendar."""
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
    """Construye el payload de actualización parcial para la API de Google Calendar."""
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


def _execute_once(request_callable: Callable[[], Any]) -> Any:
    """Ejecuta una petición no idempotente sin reintentos ante fallos de red o timeout."""
    try:
        return request_callable()
    except NETWORK_ERRORS as net_exc:
        logger.error(f"Error de conexión en operación no idempotente: {net_exc}")
        _raise_mapped_network_error(net_exc)


def _execute_with_retry(
    request_callable: Callable[[], Any],
    max_retries: int = 2,
    delay_seconds: float = 0.5,
) -> Any:
    """Ejecuta una petición idempotente con reintentos ante fallos transitorios."""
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
                _raise_mapped_network_error(net_exc)


def execute_with_delegation_fallback(
    execute_request: Callable[[dict[str, Any], str], dict[str, Any]],
    body: dict[str, Any],
    attendees: list[str],
    action_label: str,
) -> dict[str, Any]:
    """Ejecuta insert/patch sin reintentos y aplica fallback si falta delegación."""
    send_updates = "all" if attendees else "none"
    try:
        return _execute_once(lambda: execute_request(body, send_updates))
    except HttpError as exc:
        if not _is_domain_delegation_error(exc):
            logger.error(f"Error al {action_label} en Google Calendar: {exc}")
            raise CalendarUnavailableError(
                f"Error al {action_label} en Google Calendar: {exc.reason}"
            ) from exc

    logger.warning(
        "Service Account sin Domain-Wide Delegation: registrando participantes en la descripción."
    )
    _apply_attendees_fallback(body, attendees)
    try:
        return _execute_once(lambda: execute_request(body, "none"))
    except HttpError as retry_exc:
        logger.error(
            f"Error al {action_label} en Google Calendar tras fallback: {retry_exc}"
        )
        raise CalendarUnavailableError(
            f"Error al {action_label} en Google Calendar: {retry_exc.reason}"
        ) from retry_exc


def parse_event_datetime_dict(date_dict: dict[str, Any]) -> datetime:
    """Convierte fecha/hora de Google Calendar a datetime timezone-aware en Santiago."""
    date_str = date_dict.get("dateTime") or date_dict.get("date")
    if not date_str:
        return datetime.now(SANTIAGO_TZ)
    return ensure_santiago(datetime.fromisoformat(date_str))


def _extract_event_summary(raw_event: dict[str, Any]) -> str:
    """Obtiene el resumen normalizado del evento o un marcador según su estado."""
    raw_summary = raw_event.get("summary")
    if isinstance(raw_summary, str) and raw_summary.strip():
        return raw_summary.strip()
    return (
        "(Evento cancelado)"
        if raw_event.get("status") == "cancelled"
        else "(Sin título)"
    )


def format_event_response(raw_event: dict[str, Any]) -> CalendarEventResponse:
    """Transforma la respuesta cruda de Google Calendar al esquema CalendarEventResponse."""
    attendees = [
        item.get("email")
        for item in raw_event.get("attendees", [])
        if item.get("email")
    ]
    created_str = raw_event.get("created")
    updated_str = raw_event.get("updated")
    time_zone = (
        raw_event.get("start", {}).get("timeZone")
        or raw_event.get("end", {}).get("timeZone")
        or "America/Santiago"
    )
    return CalendarEventResponse(
        id=raw_event["id"],
        summary=_extract_event_summary(raw_event),
        description=raw_event.get("description"),
        location=raw_event.get("location"),
        start_time=parse_event_datetime_dict(raw_event.get("start", {})),
        end_time=parse_event_datetime_dict(raw_event.get("end", {})),
        attendees=attendees,
        time_zone=time_zone,
        html_link=raw_event.get("htmlLink"),
        status=raw_event.get("status", "confirmed"),
        created_at=datetime.fromisoformat(created_str) if created_str else None,
        updated_at=datetime.fromisoformat(updated_str) if updated_str else None,
    )
