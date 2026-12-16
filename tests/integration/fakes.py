"""Dobles en memoria para las fronteras externas en pruebas de integración.

Sustituye exclusivamente servicios externos de terceros (Firebase Auth y Google
Calendar API) manteniendo reales la lógica de negocio, guards y PostgreSQL.
"""

from datetime import datetime
from email.message import EmailMessage
from typing import Any

from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
)
from app.shared.calendar.services.calendar_transport import CalendarEventNotFoundError
from app.shared.time_utils import SANTIAGO_TZ, ensure_santiago


class FakeFirebaseRegistry:
    """Registro en memoria de tokens simulados para verify_firebase_token."""

    def __init__(self) -> None:
        self._tokens: dict[str, dict[str, Any]] = {}
        self._seq: int = 0

    def register(
        self,
        token: str,
        email: str,
        name: str | None = None,
        uid: str | None = None,
    ) -> dict[str, Any]:
        """Registra un token Bearer asociado a un payload decodificado de Firebase."""
        self._seq += 1
        payload: dict[str, Any] = {
            "uid": uid or f"firebase-uid-{self._seq}",
            "email": email,
            "name": name,
            "email_verified": True,
        }
        self._tokens[token] = payload
        return payload

    def verify_token(self, token: str) -> dict[str, Any] | None:
        """Simula verify_firebase_token retornando el payload o None si no existe."""
        return self._tokens.get(token)


class FakeCalendarService:
    """Implementación en memoria de CalendarService para pruebas de integración."""

    def __init__(self) -> None:
        self.events: dict[str, CalendarEventResponse] = {}
        self.cancelled_events: dict[str, CalendarEventResponse] = {}
        self.incremental_events: list[dict[str, Any]] = []
        self.next_sync_token: str | None = "fake-sync-token-1"
        self._seq: int = 0

    def get_client(self) -> object:
        """Simula un cliente inicializado sin acceder a archivos de credenciales."""
        return object()

    def create_event(
        self,
        event_data: CalendarEventCreate,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Crea y almacena en memoria un evento simulado de Google Calendar."""
        self._seq += 1
        event_id = f"cal-evt-{self._seq}"
        now = datetime.now(SANTIAGO_TZ)
        event = CalendarEventResponse(
            id=event_id,
            summary=event_data.summary,
            description=event_data.description,
            location=event_data.location,
            start_time=event_data.start_time,
            end_time=event_data.end_time,
            attendees=list(event_data.attendees),
            time_zone=event_data.time_zone,
            html_link=f"https://calendar.google.com/event?eid={event_id}",
            status="confirmed",
            created_at=now,
            updated_at=now,
        )
        self.events[event_id] = event
        self.cancelled_events.pop(event_id, None)
        return event

    def get_event(
        self,
        event_id: str,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Retorna el evento almacenado o lanza CalendarEventNotFoundError si no existe."""
        event = self.events.get(event_id)
        if event is None:
            raise CalendarEventNotFoundError(
                f"Evento {event_id} no encontrado en FakeCalendarService."
            )
        return event

    def update_event(
        self,
        event_id: str,
        event_data: CalendarEventUpdate,
        calendar_id: str | None = None,
    ) -> CalendarEventResponse:
        """Actualiza parcialmente un evento existente en memoria."""
        existing = self.get_event(event_id, calendar_id=calendar_id)
        updates = event_data.model_dump(exclude_unset=True)
        updated = existing.model_copy(
            update={
                **{k: v for k, v in updates.items() if v is not None},
                "updated_at": datetime.now(SANTIAGO_TZ),
            }
        )
        self.events[event_id] = updated
        return updated

    def delete_event(
        self,
        event_id: str,
        calendar_id: str | None = None,
    ) -> bool:
        """Elimina un evento de memoria registrando su versión cancelada."""
        existing = self.events.pop(event_id, None)
        if existing is None:
            raise CalendarEventNotFoundError(
                f"Evento {event_id} no encontrado para eliminar en FakeCalendarService."
            )
        self.cancelled_events[event_id] = existing.model_copy(
            update={"status": "cancelled", "updated_at": datetime.now(SANTIAGO_TZ)}
        )
        return True

    def list_events(
        self,
        calendar_id: str | None = None,
        time_min: datetime | None = None,
        time_max: datetime | None = None,
        max_results: int = 50,
        show_deleted: bool = False,
    ) -> CalendarEventListResponse:
        """Lista los eventos almacenados filtrando opcionalmente por ventana y borrados."""
        pool = list(self.events.values())
        if show_deleted:
            pool.extend(self.cancelled_events.values())

        min_dt = ensure_santiago(time_min) if time_min is not None else None
        max_dt = ensure_santiago(time_max) if time_max is not None else None

        filtered: list[CalendarEventResponse] = []
        for event in pool:
            ev_start = ensure_santiago(event.start_time)
            ev_end = ensure_santiago(event.end_time)
            if min_dt is not None and ev_end < min_dt:
                continue
            if max_dt is not None and ev_start > max_dt:
                continue
            filtered.append(event)

        sliced = filtered[:max_results]
        return CalendarEventListResponse(items=sliced, total_count=len(sliced))

    def list_events_incremental(
        self,
        sync_token: str | None = None,
        calendar_id: str | None = None,
        show_deleted: bool = True,
        max_pages: int = 50,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Retorna los eventos crudos configurados para probar sincronización incremental."""
        items = list(self.incremental_events)
        if not show_deleted:
            items = [item for item in items if item.get("status") != "cancelled"]
        return items, self.next_sync_token


def assert_has_valid_ics_attachment(msg: EmailMessage, expected_summary: str) -> None:
    """Verifica que un correo contenga un adjunto text/calendar RFC 5545 válido."""
    cal_parts = [
        part for part in msg.walk() if part.get_content_type() == "text/calendar"
    ]
    assert len(cal_parts) == 1, "Se esperaba exactamente una parte MIME text/calendar."
    raw_payload = cal_parts[0].get_payload(decode=True)
    assert isinstance(raw_payload, bytes) and raw_payload
    ics_text = raw_payload.decode("utf-8")
    for token in (
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "UID:",
        "DTSTART:",
        "DTEND:",
        "SUMMARY:",
        expected_summary,
    ):
        assert token in ics_text, f"Falta '{token}' en el adjunto iCalendar."
