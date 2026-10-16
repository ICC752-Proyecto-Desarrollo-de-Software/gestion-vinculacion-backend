"""Pruebas unitarias para el servicio compartido de Google Calendar (app/shared/calendar).

Valida schemas de eventos, parsing de fechas y operaciones CRUD del servicio.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from app.shared.calendar import (
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
    CalendarService,
)


@pytest.fixture
def sample_event_data():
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


def test_calendar_schema_validation(sample_event_data):
    """Valida que los schemas Pydantic procesen correctamente los campos del evento."""
    assert sample_event_data.summary == "Taller Vocacional - Liceo Pablo Neruda"
    assert sample_event_data.attendees == ["laborante1@ufromail.cl"]
    assert sample_event_data.end_time > sample_event_data.start_time


def test_calendar_schema_update():
    """Valida la actualización parcial de atributos de un evento."""
    update = CalendarEventUpdate(
        summary="Nombre Modificado",
        location="Nueva Ubicación",
    )
    assert update.summary == "Nombre Modificado"
    assert update.location == "Nueva Ubicación"
    assert update.description is None


def test_service_without_credentials_raises_error():
    """Valida que CalendarService lance RuntimeError si no existen credenciales configuradas."""
    service = CalendarService()
    with (
        patch.object(service, "_resolve_credentials_path", return_value=None),
        pytest.raises(
            RuntimeError, match="Credenciales de Google Calendar no configuradas"
        ),
    ):
        service.get_client()


def test_service_create_event_call(sample_event_data):
    """Valida que create_event invoque correctamente la API de Google Calendar."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events

    mock_events.insert.return_value.execute.return_value = {
        "id": "new-evt-123",
        "summary": sample_event_data.summary,
        "description": sample_event_data.description,
        "location": sample_event_data.location,
        "start": {"dateTime": sample_event_data.start_time.isoformat()},
        "end": {"dateTime": sample_event_data.end_time.isoformat()},
        "attendees": [{"email": "laborante1@ufromail.cl"}],
        "htmlLink": "https://calendar.google.com/event?eid=new-evt-123",
        "status": "confirmed",
    }

    with patch.object(service, "get_client", return_value=mock_client):
        result = service.create_event(sample_event_data)

    assert result.id == "new-evt-123"
    assert result.summary == sample_event_data.summary
    mock_events.insert.assert_called_once()


def test_service_list_events_call(sample_event_data):
    """Valida que list_events obtenga y formatee la lista de eventos desde Google Calendar."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events

    mock_events.list.return_value.execute.return_value = {
        "items": [
            {
                "id": "evt-list-1",
                "summary": "Evento en lista",
                "description": "Detalle",
                "start": {"dateTime": sample_event_data.start_time.isoformat()},
                "end": {"dateTime": sample_event_data.end_time.isoformat()},
                "attendees": [],
                "htmlLink": "https://calendar.google.com/event?eid=1",
                "status": "confirmed",
            }
        ]
    }

    with patch.object(service, "get_client", return_value=mock_client):
        result = service.list_events()

    assert isinstance(result, CalendarEventListResponse)
    assert result.total_count == 1
    assert result.items[0].id == "evt-list-1"
    mock_events.list.assert_called_once()


def test_service_get_event_call(sample_event_data):
    """Valida que get_event recupere un evento específico por su ID."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events

    mock_events.get.return_value.execute.return_value = {
        "id": "evt-single-123",
        "summary": "Evento Individual",
        "start": {"dateTime": sample_event_data.start_time.isoformat()},
        "end": {"dateTime": sample_event_data.end_time.isoformat()},
        "attendees": [],
        "htmlLink": "https://calendar.google.com/event?eid=single",
        "status": "confirmed",
    }

    with patch.object(service, "get_client", return_value=mock_client):
        result = service.get_event("evt-single-123")

    assert isinstance(result, CalendarEventResponse)
    assert result.id == "evt-single-123"
    assert result.summary == "Evento Individual"
    mock_events.get.assert_called_once()


def test_service_update_event_call():
    """Valida que update_event envíe correctamente el patch a Google Calendar."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events

    # Mock del get previo que hace update_event para verificar existencia
    mock_events.get.return_value.execute.return_value = {
        "id": "evt-to-update",
        "summary": "Evento Viejo",
        "start": {"dateTime": "2026-10-20T10:00:00Z"},
        "end": {"dateTime": "2026-10-20T12:00:00Z"},
    }
    # Mock del patch
    mock_events.patch.return_value.execute.return_value = {
        "id": "evt-to-update",
        "summary": "Evento Actualizado",
        "location": "Sala Magna",
        "start": {"dateTime": "2026-10-20T10:00:00Z"},
        "end": {"dateTime": "2026-10-20T12:00:00Z"},
        "status": "confirmed",
    }

    update_payload = CalendarEventUpdate(
        summary="Evento Actualizado",
        location="Sala Magna",
    )

    with patch.object(service, "get_client", return_value=mock_client):
        result = service.update_event("evt-to-update", update_payload)

    assert result.id == "evt-to-update"
    assert result.summary == "Evento Actualizado"
    assert result.location == "Sala Magna"
    mock_events.patch.assert_called_once()


def test_service_delete_event_call():
    """Valida que delete_event invoque la API de eliminación en Google Calendar."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events
    mock_events.delete.return_value.execute.return_value = {}

    with patch.object(service, "get_client", return_value=mock_client):
        success = service.delete_event("evt-to-delete-123", calendar_id="primary")

    assert success is True
    mock_events.delete.assert_called_once_with(
        calendarId="primary",
        eventId="evt-to-delete-123",
        sendUpdates="all",
    )
