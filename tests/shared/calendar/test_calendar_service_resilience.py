"""Pruebas de resiliencia, concurrencia y mapeo de transporte para CalendarService."""

import concurrent.futures
import threading
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import httplib2
import pytest
from google.auth.exceptions import GoogleAuthError
from googleapiclient.errors import HttpError

from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventCreate,
    CalendarEventUpdate,
)
from app.shared.calendar.services.calendar_service import (
    CalendarEventNotFoundError,
    CalendarPaginationLimitError,
    CalendarService,
    CalendarTimeoutError,
    CalendarUnavailableError,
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


def _build_fake_resource(
    created_resources: list[MagicMock], *, with_root_desc: bool = False
) -> MagicMock:
    """Crea un Resource simulado para verificar aislamiento por hilo."""
    res = MagicMock()
    if with_root_desc:
        res._rootDesc = {"name": "calendar", "version": "v3"}
    created_resources.append(res)
    return res


def test_get_client_isolates_resource_per_thread() -> None:
    """Valida que get_client() cree un Resource aislado por hilo usando build_from_document."""
    service = CalendarService()
    created_resources: list[MagicMock] = []
    barrier = threading.Barrier(2)

    def _call_in_thread() -> MagicMock:
        barrier.wait(timeout=5)
        return service.get_client()

    with (
        patch.object(
            service, "_resolve_credentials_path", return_value="/fake/creds.json"
        ),
        patch(
            "app.shared.calendar.services.calendar_service.service_account.Credentials.from_service_account_file",
            return_value=MagicMock(),
        ),
        patch(
            "app.shared.calendar.services.calendar_service.build",
            side_effect=lambda *a, **kw: _build_fake_resource(
                created_resources, with_root_desc=True
            ),
        ),
        patch(
            "app.shared.calendar.services.calendar_service.build_from_document",
            side_effect=lambda *a, **kw: _build_fake_resource(created_resources),
        ) as mock_from_doc,
        concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor,
    ):
        f1 = executor.submit(_call_in_thread)
        f2 = executor.submit(_call_in_thread)
        r1, r2 = f1.result(), f2.result()

    assert r1 is not r2
    assert len(created_resources) == 2
    assert mock_from_doc.call_count == 1


def test_credentials_refresh_is_serialized_with_lock() -> None:
    """Valida que el refresco de credenciales ejecute bajo _refresh_lock sin carreras."""
    service = CalendarService()
    active_refreshes = 0
    max_concurrent = 0
    counter_lock = threading.Lock()

    def _slow_refresh(_request: object) -> None:
        nonlocal active_refreshes, max_concurrent
        with counter_lock:
            active_refreshes += 1
            max_concurrent = max(max_concurrent, active_refreshes)
        time.sleep(0.02)
        with counter_lock:
            active_refreshes -= 1

    mock_creds = MagicMock()
    mock_creds.refresh = _slow_refresh

    with patch(
        "app.shared.calendar.services.calendar_service.service_account.Credentials.from_service_account_file",
        return_value=mock_creds,
    ):
        wrapped = service._get_or_create_credentials("/fake/creds.json")
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(wrapped.refresh, None) for _ in range(3)]
            for future in futures:
                future.result()

    assert max_concurrent == 1


def test_create_event_does_not_retry_on_timeout(
    sample_event_data: CalendarEventCreate,
) -> None:
    """Valida que create_event no reintente ante TimeoutError y lance CalendarTimeoutError."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_req = MagicMock()
    mock_req.execute.side_effect = TimeoutError("read timed out")
    mock_client.events.return_value.insert.return_value = mock_req

    with (
        patch.object(service, "get_client", return_value=mock_client),
        pytest.raises(CalendarTimeoutError),
    ):
        service.create_event(sample_event_data)

    assert mock_req.execute.call_count == 1


def test_update_event_does_not_retry_patch_on_timeout() -> None:
    """Valida que update_event no reintente patch ante TimeoutError y lance CalendarTimeoutError."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_get_req = MagicMock()
    mock_get_req.execute.return_value = {
        "id": "evt-1",
        "start": {"timeZone": "America/Santiago"},
    }
    mock_patch_req = MagicMock()
    mock_patch_req.execute.side_effect = TimeoutError("patch timed out")

    mock_client.events.return_value.get.return_value = mock_get_req
    mock_client.events.return_value.patch.return_value = mock_patch_req

    with (
        patch.object(service, "get_client", return_value=mock_client),
        pytest.raises(CalendarTimeoutError),
    ):
        service.update_event("evt-1", CalendarEventUpdate(summary="Nuevo"))

    assert mock_patch_req.execute.call_count == 1


def test_update_event_distinguishes_404_vs_503() -> None:
    """Valida que update_event distinga 404 (CalendarEventNotFoundError) de 503 (CalendarUnavailableError)."""
    service = CalendarService()
    mock_client = MagicMock()

    err_404 = HttpError(MagicMock(status=404, reason="Not Found"), b"Not Found")
    err_503 = HttpError(
        MagicMock(status=503, reason="Service Unavailable"), b"Unavailable"
    )

    mock_client.events.return_value.get.return_value.execute.side_effect = err_404
    with (
        patch.object(service, "get_client", return_value=mock_client),
        pytest.raises(CalendarEventNotFoundError),
    ):
        service.update_event("evt-404", CalendarEventUpdate(summary="X"))

    mock_client.events.return_value.get.return_value.execute.side_effect = err_503
    with (
        patch.object(service, "get_client", return_value=mock_client),
        pytest.raises(CalendarUnavailableError),
    ):
        service.update_event("evt-503", CalendarEventUpdate(summary="X"))


def test_watch_events_does_not_retry_on_timeout() -> None:
    """Valida que watch_events no reintente ante TimeoutError y lance CalendarTimeoutError."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_req = MagicMock()
    mock_req.execute.side_effect = TimeoutError("watch timed out")
    mock_client.events.return_value.watch.return_value = mock_req

    with (
        patch.object(service, "get_client", return_value=mock_client),
        pytest.raises(CalendarTimeoutError),
    ):
        service.watch_events(callback_url="https://api.test.cl/hook", token="sec")

    assert mock_req.execute.call_count == 1


def test_list_events_incremental_respects_max_pages() -> None:
    """Valida que list_events_incremental lance CalendarPaginationLimitError al alcanzar max_pages."""
    service = CalendarService()
    mock_client = MagicMock()
    pages = [
        {"items": [{"id": f"evt-{i}"}], "nextPageToken": f"page-{i + 1}"}
        for i in range(5)
    ]
    mock_client.events.return_value.list.return_value.execute.side_effect = pages

    with (
        patch.object(service, "get_client", return_value=mock_client),
        pytest.raises(CalendarPaginationLimitError),
    ):
        service.list_events_incremental(max_pages=3)

    assert mock_client.events.return_value.list.call_count == 3


def test_httplib2_error_maps_to_unavailable() -> None:
    """Valida que httplib2.HttpLib2Error se traduzca a CalendarUnavailableError."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_client.events.return_value.list.return_value.execute.side_effect = (
        httplib2.HttpLib2Error("socket closed")
    )

    with (
        patch.object(service, "get_client", return_value=mock_client),
        patch("app.shared.calendar.services.calendar_transport.time.sleep"),
        pytest.raises(CalendarUnavailableError),
    ):
        service.list_events()


def test_google_auth_error_maps_to_unavailable() -> None:
    """Valida que GoogleAuthError se traduzca a CalendarUnavailableError."""
    service = CalendarService()
    mock_client = MagicMock()
    mock_client.events.return_value.list.return_value.execute.side_effect = (
        GoogleAuthError("invalid_grant")
    )

    with (
        patch.object(service, "get_client", return_value=mock_client),
        patch("app.shared.calendar.services.calendar_transport.time.sleep"),
        pytest.raises(CalendarUnavailableError),
    ):
        service.list_events()


def test_list_events_http_500_maps_to_unavailable() -> None:
    """Valida que list_events lance CalendarUnavailableError ante un HttpError 500."""
    service = CalendarService()
    mock_client = MagicMock()
    err_500 = HttpError(
        MagicMock(status=500, reason="Internal Server Error"), b"Internal Error"
    )
    mock_client.events.return_value.list.return_value.execute.side_effect = err_500

    with (
        patch.object(service, "get_client", return_value=mock_client),
        patch("app.shared.calendar.services.calendar_transport.time.sleep"),
        pytest.raises(CalendarUnavailableError),
    ):
        service.list_events()


def test_get_event_http_500_maps_to_unavailable() -> None:
    """Valida que get_event lance CalendarUnavailableError ante un HttpError 500."""
    service = CalendarService()
    mock_client = MagicMock()
    err_500 = HttpError(
        MagicMock(status=500, reason="Internal Server Error"), b"Internal Error"
    )
    mock_client.events.return_value.get.return_value.execute.side_effect = err_500

    with (
        patch.object(service, "get_client", return_value=mock_client),
        patch("app.shared.calendar.services.calendar_transport.time.sleep"),
        pytest.raises(CalendarUnavailableError),
    ):
        service.get_event("evt-500")


def test_delete_event_http_500_maps_to_unavailable() -> None:
    """Valida que delete_event lance CalendarUnavailableError ante un HttpError 500."""
    service = CalendarService()
    mock_client = MagicMock()
    err_500 = HttpError(
        MagicMock(status=500, reason="Internal Server Error"), b"Internal Error"
    )
    mock_client.events.return_value.delete.return_value.execute.side_effect = err_500

    with (
        patch.object(service, "get_client", return_value=mock_client),
        patch("app.shared.calendar.services.calendar_transport.time.sleep"),
        pytest.raises(CalendarUnavailableError),
    ):
        service.delete_event("evt-500")


def test_get_client_without_credentials_raises_unavailable() -> None:
    """Valida que get_client() lance CalendarUnavailableError si faltan credenciales."""
    service = CalendarService()

    with (
        patch.object(service, "_resolve_credentials_path", return_value=None),
        pytest.raises(CalendarUnavailableError),
    ):
        service.get_client()
