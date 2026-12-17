"""Schemas para el servicio compartido de Google Calendar."""

from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventBase,
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
)

__all__ = [
    "CalendarEventBase",
    "CalendarEventCreate",
    "CalendarEventListResponse",
    "CalendarEventResponse",
    "CalendarEventUpdate",
]
