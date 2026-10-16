"""Schemas para el módulo de Google Calendar."""

from app.modules.calendar.schemas.calendar_schema import (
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
