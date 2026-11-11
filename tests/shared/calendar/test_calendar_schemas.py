"""Pruebas unitarias para los esquemas Pydantic del módulo de Google Calendar.

Valida la construcción de eventos, coherencia en rangos de fechas (inicio y fin),
asignación de asistentes y actualización parcial de atributos en CalendarEventCreate y CalendarEventUpdate.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventUpdate,
)


@pytest.fixture
def sample_event_data() -> CalendarEventCreate:
    """Genera datos de prueba válidos para un evento de calendario."""
    now = datetime.now(UTC)
    return CalendarEventCreate(
        summary="Taller Vocacional - Liceo Pablo Neruda",
        description="Presentación de carreras de ingeniería.",
        location="Temuco, Calle Balmaceda 123",
        start_time=now + timedelta(days=1),
        end_time=now + timedelta(days=1, hours=2),
        attendees=["laborante1@ufromail.cl"],
        time_zone="America/Santiago",
    )


def test_calendar_schema_validation(sample_event_data: CalendarEventCreate) -> None:
    """Valida que los esquemas Pydantic procesen correctamente los campos del evento."""
    assert sample_event_data.summary == "Taller Vocacional - Liceo Pablo Neruda"
    assert sample_event_data.attendees == ["laborante1@ufromail.cl"]
    assert sample_event_data.end_time > sample_event_data.start_time


def test_calendar_schema_update() -> None:
    """Valida la actualización parcial de atributos de un evento."""
    update = CalendarEventUpdate(
        summary="Nombre Modificado",
        location="Nueva Ubicación",
    )
    assert update.summary == "Nombre Modificado"
    assert update.location == "Nueva Ubicación"
    assert update.description is None
