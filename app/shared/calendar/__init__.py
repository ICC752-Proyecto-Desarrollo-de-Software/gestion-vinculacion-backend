"""Módulo compartido de integración con Google Calendar API.
Provee esquemas y servicios para la sincronización automática de actividades.
"""

from app.shared.calendar.calendar_schema import (
    CalendarEventBase,
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
)
from app.shared.calendar.calendar_service import (
    CalendarService,
    get_calendar_service,
)

__all__ = [
    "CalendarEventBase",
    "CalendarEventCreate",
    "CalendarEventListResponse",
    "CalendarEventResponse",
    "CalendarEventUpdate",
    "CalendarService",
    "get_calendar_service",
]
