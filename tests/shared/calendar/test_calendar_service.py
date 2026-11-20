"""Pruebas unitarias para la lógica de negocio en CalendarService.

Valida la integración con la API de Google Calendar: inicialización de credenciales,
operaciones CRUD sobre eventos, deserialización de respuestas y manejo de errores.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from googleapiclient.errors import HttpError

from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventListResponse,
    CalendarEventResponse,
    CalendarEventUpdate,
)
from app.shared.calendar.services.calendar_service import (
    CalendarEventNotFoundError,
    CalendarService,
)
from app.shared.calendar.services.calendar_sync_service import parse_event_datetime
from app.shared.time_utils import SANTIAGO_TZ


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


def test_service_without_credentials_raises_error() -> None:
    """Valida que CalendarService lance RuntimeError si no existen credenciales configuradas."""
    service = CalendarService()
    with (
        patch.object(service, "_resolve_credentials_path", return_value=None),
        pytest.raises(
            RuntimeError, match="Credenciales de Google Calendar no configuradas"
        ),
    ):
        service.get_client()


def test_service_create_event_call(sample_event_data: CalendarEventCreate) -> None:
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


def test_service_list_events_call(sample_event_data: CalendarEventCreate) -> None:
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


def test_service_get_event_call(sample_event_data: CalendarEventCreate) -> None:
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


def test_service_update_event_call() -> None:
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


def test_service_delete_event_call() -> None:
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


def test_service_list_events_show_deleted() -> None:
    """Valida que list_events con show_deleted=True omita orderBy e incluya showDeleted=True."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events
    mock_events.list.return_value.execute.return_value = {"items": []}

    with patch.object(service, "get_client", return_value=mock_client):
        result = service.list_events(show_deleted=True)

    assert isinstance(result, CalendarEventListResponse)
    mock_events.list.assert_called_once()
    _, kwargs = mock_events.list.call_args
    assert kwargs.get("showDeleted") is True
    assert "orderBy" not in kwargs


def test_service_get_event_not_found_raises_calendar_event_not_found_error() -> None:
    """Valida que get_event lance CalendarEventNotFoundError ante respuesta HTTP 404 de Google."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events

    mock_resp = MagicMock(status=404, reason="Not Found")
    http_error = HttpError(mock_resp, b"Event not found")
    mock_events.get.return_value.execute.side_effect = http_error

    with (
        patch.object(service, "get_client", return_value=mock_client),
        pytest.raises(
            CalendarEventNotFoundError, match="no encontrado en Google Calendar"
        ),
    ):
        service.get_event("non-existent-id")


def test_service_format_event_response_tolerates_missing_or_empty_summary() -> None:
    """Valida que _format_event_response tolere eventos sin summary o cancelados sin fallar."""
    service = CalendarService()
    raw_cancelled = {
        "id": "evt-no-summary-canc",
        "status": "cancelled",
        "start": {"dateTime": "2026-11-20T10:00:00Z"},
        "end": {"dateTime": "2026-11-20T12:00:00Z"},
    }
    resp = service._format_event_response(raw_cancelled)
    assert resp.summary == "(Evento cancelado)"
    assert resp.status == "cancelled"

    raw_active_untitled = {
        "id": "evt-no-summary-act",
        "status": "confirmed",
        "start": {"dateTime": "2026-11-20T10:00:00Z"},
        "end": {"dateTime": "2026-11-20T12:00:00Z"},
    }
    resp2 = service._format_event_response(raw_active_untitled)
    assert resp2.summary == "(Sin título)"


def test_format_event_response_tolerates_same_start_and_end() -> None:
    """Valida que _format_event_response no colapse si un evento de Google Calendar tiene start == end."""
    service = CalendarService()
    raw_same_time = {
        "id": "evt-same-time-google",
        "status": "confirmed",
        "start": {"dateTime": "2026-11-20T10:00:00-03:00"},
        "end": {"dateTime": "2026-11-20T10:00:00-03:00"},
    }
    resp = service._format_event_response(raw_same_time)
    assert resp.id == "evt-same-time-google"
    assert resp.start_time == resp.end_time


def test_parse_event_datetime_never_returns_naive() -> None:
    """Valida que _parse_event_datetime y parse_event_datetime siempre retornen datetimes timezone-aware."""
    service = CalendarService()

    # 1. Caso fecha sin hora (all-day event: 'date')
    all_day = {"date": "2026-11-20"}
    dt1 = service._parse_event_datetime(all_day)
    assert dt1.tzinfo is not None
    assert dt1.tzinfo == SANTIAGO_TZ
    assert dt1.year == 2026 and dt1.month == 11 and dt1.day == 20

    dt1_sync = parse_event_datetime(all_day)
    assert dt1_sync.tzinfo is not None
    assert dt1_sync.tzinfo == SANTIAGO_TZ

    # 2. Caso dateTime con offset UTC
    aware_utc = {"dateTime": "2026-11-20T15:00:00Z"}
    dt2 = service._parse_event_datetime(aware_utc)
    assert dt2.tzinfo is not None
    assert dt2.tzinfo == SANTIAGO_TZ

    dt2_sync = parse_event_datetime(aware_utc)
    assert dt2_sync.tzinfo is not None
    assert dt2_sync.tzinfo == SANTIAGO_TZ

    # 3. Caso diccionario vacío (fallback datetime.now)
    dt3 = service._parse_event_datetime({})
    assert dt3.tzinfo is not None
    assert dt3.tzinfo == SANTIAGO_TZ

    dt3_sync = parse_event_datetime({})
    assert dt3_sync.tzinfo is not None
    assert dt3_sync.tzinfo == SANTIAGO_TZ


def test_list_events_incremental_multi_page_pagination() -> None:
    """Valida que list_events_incremental itere sobre múltiples páginas acumulando todos los items."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events

    # Página 1 retorna nextPageToken; Página 2 retorna nextSyncToken sin nextPageToken
    page_1_resp = {
        "items": [{"id": "evt-p1-1"}, {"id": "evt-p1-2"}],
        "nextPageToken": "token-page-2",
    }
    page_2_resp = {
        "items": [{"id": "evt-p2-1"}],
        "nextSyncToken": "final-sync-token-xyz",
    }

    mock_req1 = MagicMock()
    mock_req1.execute.return_value = page_1_resp
    mock_req2 = MagicMock()
    mock_req2.execute.return_value = page_2_resp

    mock_events.list.side_effect = [mock_req1, mock_req2]

    with patch.object(service, "get_client", return_value=mock_client):
        items, next_sync_token = service.list_events_incremental(
            sync_token="initial-token"
        )

    assert len(items) == 3
    assert [item["id"] for item in items] == ["evt-p1-1", "evt-p1-2", "evt-p2-1"]
    assert next_sync_token == "final-sync-token-xyz"
    assert mock_events.list.call_count == 2

    # Verificar parámetros de llamadas
    first_call_kwargs = mock_events.list.call_args_list[0].kwargs
    second_call_kwargs = mock_events.list.call_args_list[1].kwargs

    assert first_call_kwargs.get("syncToken") == "initial-token"
    assert "pageToken" not in first_call_kwargs
    assert second_call_kwargs.get("pageToken") == "token-page-2"


def test_list_events_incremental_http_410_restarts_clean_full_sync() -> None:
    """Valida que un HTTP 410 (Gone) con syncToken reinicie automáticamente la sincronización completa."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events

    mock_410_resp = MagicMock(status=410, reason="Gone")
    http_error_410 = HttpError(mock_410_resp, b"Sync token is no longer valid")

    clean_sync_resp = {
        "items": [{"id": "fresh-event-1"}],
        "nextSyncToken": "brand-new-sync-token",
    }

    mock_req_fail = MagicMock()
    mock_req_fail.execute.side_effect = http_error_410

    mock_req_success = MagicMock()
    mock_req_success.execute.return_value = clean_sync_resp

    mock_events.list.side_effect = [mock_req_fail, mock_req_success]

    with patch.object(service, "get_client", return_value=mock_client):
        items, next_sync_token = service.list_events_incremental(
            sync_token="expired-token-123"
        )

    assert len(items) == 1
    assert items[0]["id"] == "fresh-event-1"
    assert next_sync_token == "brand-new-sync-token"

    # La primera llamada intentó con el syncToken expirado; la segunda reintentó sin syncToken
    assert mock_events.list.call_count == 2
    first_kwargs = mock_events.list.call_args_list[0].kwargs
    second_kwargs = mock_events.list.call_args_list[1].kwargs

    assert first_kwargs.get("syncToken") == "expired-token-123"
    assert "syncToken" not in second_kwargs


def test_list_events_incremental_other_http_error_raises_runtime_error() -> None:
    """Valida que otros errores HTTP distintos a 410 lancen RuntimeError sin reintento de resincronización."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_events = MagicMock()
    mock_client.events.return_value = mock_events

    mock_500_resp = MagicMock(status=500, reason="Internal Server Error")
    http_error_500 = HttpError(mock_500_resp, b"Google Calendar Backend Error")

    mock_req_fail = MagicMock()
    mock_req_fail.execute.side_effect = http_error_500
    mock_events.list.return_value = mock_req_fail

    with (
        patch.object(service, "get_client", return_value=mock_client),
        pytest.raises(
            RuntimeError, match="Error al consultar cambios en Google Calendar"
        ),
    ):
        service.list_events_incremental(sync_token="any-token")

    assert mock_events.list.call_count == 1
