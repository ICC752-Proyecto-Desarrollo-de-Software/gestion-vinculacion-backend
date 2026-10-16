"""Services para el módulo de Google Calendar."""

from app.modules.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)

__all__ = [
    "CalendarService",
    "get_calendar_service",
]
