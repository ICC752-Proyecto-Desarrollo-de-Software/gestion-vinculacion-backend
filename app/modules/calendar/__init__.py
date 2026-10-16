"""Módulo de integración con Google Calendar API.

Permite sincronizar y agendar automáticamente actividades y eventos de vinculación
en calendarios institucionales de Google Calendar mediante Google Service Account.
"""

from app.modules.calendar.routers.calendar_router import router as calendar_router
from app.modules.calendar.schemas.calendar_schema import (
    CalendarEventBase,
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
)
from app.modules.calendar.services.calendar_service import (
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
    "calendar_router",
    "get_calendar_service",
]
