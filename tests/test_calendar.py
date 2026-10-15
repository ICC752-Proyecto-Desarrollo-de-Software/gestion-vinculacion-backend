"""Pruebas unitarias para el módulo de Google Calendar.
Valida schemas de eventos, servicio de sincronización y endpoints REST.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import auth_guard, coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.main import app
from app.shared.calendar import (
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
    CalendarService,
    get_calendar_service,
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


@pytest.fixture
def mock_coordinator_user():
    """Simula un usuario autenticado con rol de Coordinador."""
    return FirebaseUserSchema(
        uid="coord-123",
        email="coordinador@ufrontera.cl",
        name="Coordinador de Vinculación",
    )


@pytest.fixture
def mock_calendar_service():
    """Crea un mock del CalendarService."""
    service = MagicMock(spec=CalendarService)
    return service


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


def test_calendar_status_endpoint():
    """Verifica que el endpoint /calendar/status responda adecuadamente."""
    client = TestClient(app)
    response = client.get("/calendar/status")
    assert response.status_code == 200
    json_data = response.json()
    assert "status" in json_data
    assert json_data["status"] in ["ok", "degraded"]


def test_create_event_endpoint_with_coordinator(
    sample_event_data, mock_coordinator_user, mock_calendar_service
):
    """Verifica que un coordinador pueda crear un evento en el endpoint /calendar/events."""
    mock_event_response = CalendarEventResponse(
        id="google-event-id-999",
        summary=sample_event_data.summary,
        description=sample_event_data.description,
        location=sample_event_data.location,
        start_time=sample_event_data.start_time,
        end_time=sample_event_data.end_time,
        attendees=sample_event_data.attendees,
        time_zone=sample_event_data.time_zone,
        html_link="https://calendar.google.com/event?eid=google-event-id-999",
        status="confirmed",
    )
    mock_calendar_service.create_event.return_value = mock_event_response

    app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator_user
    app.dependency_overrides[get_calendar_service] = lambda: mock_calendar_service

    client = TestClient(app)
    payload = {
        "summary": sample_event_data.summary,
        "description": sample_event_data.description,
        "location": sample_event_data.location,
        "start_time": sample_event_data.start_time.isoformat(),
        "end_time": sample_event_data.end_time.isoformat(),
        "attendees": [str(email) for email in sample_event_data.attendees],
        "time_zone": sample_event_data.time_zone,
    }

    response = client.post("/calendar/events", json=payload)

    app.dependency_overrides.clear()

    assert response.status_code == 201
    res_json = response.json()
    assert res_json["id"] == "google-event-id-999"
    assert res_json["summary"] == sample_event_data.summary


def test_list_events_endpoint(
    sample_event_data, mock_coordinator_user, mock_calendar_service
):
    """Verifica que los usuarios autenticados puedan listar eventos."""
    mock_event_response = CalendarEventResponse(
        id="google-event-id-1",
        summary="Evento 1",
        start_time=sample_event_data.start_time,
        end_time=sample_event_data.end_time,
        attendees=[],
        time_zone="America/Santiago",
        html_link="https://calendar.google.com",
        status="confirmed",
    )
    mock_calendar_service.list_events.return_value = CalendarEventListResponse(
        items=[mock_event_response],
        total_count=1,
    )

    app.dependency_overrides[auth_guard] = lambda: mock_coordinator_user
    app.dependency_overrides[get_calendar_service] = lambda: mock_calendar_service

    client = TestClient(app)
    response = client.get("/calendar/events")

    app.dependency_overrides.clear()

    assert response.status_code == 200
    res_json = response.json()
    assert res_json["total_count"] == 1
    assert res_json["items"][0]["id"] == "google-event-id-1"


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
