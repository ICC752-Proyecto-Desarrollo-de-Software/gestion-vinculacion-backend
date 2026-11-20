"""Pruebas unitarias para los esquemas Pydantic del módulo de Google Calendar.

Valida la construcción de eventos, coherencia en rangos de fechas (inicio y fin),
asignación de asistentes y actualización parcial de atributos en CalendarEventCreate y CalendarEventUpdate.
"""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventResponse,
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


def test_calendar_event_base_rejects_end_before_start() -> None:
    """Valida que CalendarEventCreate lance ValidationError si end_time es anterior a start_time."""
    now = datetime.now(UTC)
    with pytest.raises(ValidationError) as exc_info:
        CalendarEventCreate(
            summary="Evento Invalido",
            start_time=now + timedelta(hours=2),
            end_time=now + timedelta(hours=1),
        )
    assert "La fecha/hora de término debe ser estrictamente posterior" in str(
        exc_info.value
    )


def test_calendar_event_base_rejects_equal_start_and_end() -> None:
    """Valida que CalendarEventCreate lance ValidationError si end_time es igual a start_time."""
    now = datetime.now(UTC)
    with pytest.raises(ValidationError) as exc_info:
        CalendarEventCreate(
            summary="Evento Duración Cero",
            start_time=now,
            end_time=now,
        )
    assert "La fecha/hora de término debe ser estrictamente posterior" in str(
        exc_info.value
    )


def test_calendar_event_response_tolerates_same_start_and_end() -> None:
    """Valida que CalendarEventResponse tolere eventos externos con horas iguales sin lanzar ValidationError."""
    now = datetime.now(UTC)
    response = CalendarEventResponse(
        id="evt-same-time",
        summary="Evento Todo el Día",
        start_time=now,
        end_time=now,
        attendees=[],
    )
    assert response.id == "evt-same-time"
    assert response.start_time == now
    assert response.end_time == now


def test_calendar_event_update_rejects_inverted_range() -> None:
    """Valida que CalendarEventUpdate rechace start_time > end_time si ambos son provistos."""
    now = datetime.now(UTC)
    with pytest.raises(ValidationError) as exc_info:
        CalendarEventUpdate(
            start_time=now + timedelta(hours=2),
            end_time=now + timedelta(hours=1),
        )
    assert "La fecha/hora de término debe ser estrictamente posterior" in str(
        exc_info.value
    )
