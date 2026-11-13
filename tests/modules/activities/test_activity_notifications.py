"""Pruebas de los disparadores de notificación ante cancelación y cambio de horario de actividades.

Valida la integración del servicio de actividades con el servicio de notificaciones y Google Calendar,
así como los endpoints HTTP de actualización y cancelación frente a escenarios de éxito y fallo.
"""

from collections.abc import Callable, Coroutine, Generator
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_activity_recipients_provider
from app.auth.guards.auth_guard import coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.schemas.activity_schema import (
    ActivityResponse,
    ActivityUpdate,
)
from app.modules.activities.services.activity_service import ActivityService
from app.shared.calendar.schemas.calendar_schema import CalendarEventResponse
from app.shared.calendar.services.calendar_service import get_calendar_service
from app.shared.notifications.schemas.notification_schema import (
    ActivityCancelledPayload,
    ActivityRescheduledPayload,
    RecipientInfo,
)
from app.shared.notifications.services.email_sender_service import get_email_sender
from app.shared.notifications.services.notification_service import NotificationService
from tests.conftest import FailingEmailSender, InMemoryEmailSender

ACTIVITY_ID = "act-resched-1"
FUTURE_START = datetime(2030, 5, 10, 12, 0, tzinfo=UTC)
FUTURE_END = datetime(2030, 5, 10, 15, 0, tzinfo=UTC)
RECIPIENT = RecipientInfo(name="Ana Laborante", email="ana@ufromail.cl")


def _make_activity(
    start: datetime = FUTURE_START,
    end: datetime = FUTURE_END,
    activity_status: ActivityStatus = ActivityStatus.SCHEDULED,
) -> Activity:
    """Crea una instancia de Activity para pruebas."""
    return Activity(
        id_activity=ACTIVITY_ID,
        activity_start_datetime=start,
        activity_end_datetime=end,
        activity_type=ActivityType.FAIR,
        activity_status=activity_status,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )


def _make_calendar_event() -> CalendarEventResponse:
    """Crea un evento de calendario de prueba."""
    return CalendarEventResponse(
        id=ACTIVITY_ID,
        summary="Feria Científica",
        description="Feria anual",
        location="Gimnasio",
        start_time=FUTURE_START,
        end_time=FUTURE_END,
        attendees=[],
    )


def _make_service(
    notification_service: NotificationService | MagicMock | None,
    recipients_provider: Callable[[str], Coroutine[Any, Any, list[RecipientInfo]]]
    | AsyncMock
    | None,
) -> ActivityService:
    """Instancia ActivityService con dependencias mock."""
    calendar = MagicMock()
    calendar.update_event.return_value = _make_calendar_event()
    calendar.get_event.return_value = _make_calendar_event()
    return ActivityService(
        AsyncMock(),
        calendar,
        notification_service=notification_service,
        recipients_provider=recipients_provider,
    )


async def _run_update(
    service: ActivityService, activity: Activity, data: ActivityUpdate
) -> ActivityResponse:
    """Ejecuta la actualización en el servicio mockeando el repositorio."""
    with (
        patch.object(service.repository, "get_by_id", return_value=activity),
        patch.object(service.repository, "update", side_effect=lambda act: act),
    ):
        return await service.update_activity(ACTIVITY_ID, data)


async def _run_cancel(
    service: ActivityService, activity: Activity, update_status: AsyncMock
) -> dict[str, str]:
    """Ejecuta la cancelación en el servicio mockeando el repositorio."""
    with (
        patch.object(service.repository, "get_by_id", return_value=activity),
        patch.object(service.repository, "update_status", update_status),
    ):
        return await service.cancel_activity(ACTIVITY_ID)


@pytest.fixture
def coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-uid",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )


@pytest.fixture
def mock_db() -> AsyncMock:
    """Mock de sesión asíncrona de base de datos."""
    return AsyncMock()


@pytest.fixture
def mock_calendar() -> MagicMock:
    """Mock del servicio de Google Calendar."""
    calendar = MagicMock()
    calendar.update_event.return_value = _make_calendar_event()
    calendar.get_event.return_value = _make_calendar_event()
    return calendar


@pytest.fixture
def client(
    coordinator_user: FirebaseUserSchema,
    mock_db: AsyncMock,
    mock_calendar: MagicMock,
    memory_email_sender: InMemoryEmailSender,
) -> Generator[TestClient]:
    """Genera cliente de pruebas con overrides configurados y emisor de correo en memoria."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_calendar_service] = lambda: mock_calendar

    async def _provider(activity_id: str) -> list[RecipientInfo]:
        return [RECIPIENT]

    async def _get_provider() -> Callable[
        [str], Coroutine[Any, Any, list[RecipientInfo]]
    ]:
        return _provider

    app.dependency_overrides[get_activity_recipients_provider] = _get_provider
    app.dependency_overrides[get_email_sender] = lambda: memory_email_sender

    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client_failing_email(
    coordinator_user: FirebaseUserSchema,
    mock_db: AsyncMock,
    mock_calendar: MagicMock,
    failing_email_sender: FailingEmailSender,
) -> Generator[TestClient]:
    """Genera cliente de pruebas configurado con un emisor de correos que falla."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_calendar_service] = lambda: mock_calendar

    async def _provider(activity_id: str) -> list[RecipientInfo]:
        return [RECIPIENT]

    async def _get_provider() -> Callable[
        [str], Coroutine[Any, Any, list[RecipientInfo]]
    ]:
        return _provider

    app.dependency_overrides[get_activity_recipients_provider] = _get_provider
    app.dependency_overrides[get_email_sender] = lambda: failing_email_sender

    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_update_activity_reschedule_notifies_with_previous_times() -> None:
    """Verifica que reprogramar una actividad dispare notificación con las fechas previas."""
    notifier = MagicMock(spec=NotificationService)
    provider = AsyncMock(return_value=[RECIPIENT])
    service = _make_service(notifier, provider)
    new_start = FUTURE_START + timedelta(days=1)
    new_end = FUTURE_END + timedelta(days=1)

    response = await _run_update(
        service,
        _make_activity(),
        ActivityUpdate(start_datetime=new_start, end_datetime=new_end),
    )

    assert response.start_datetime == new_start
    provider.assert_awaited_once_with(ACTIVITY_ID)
    notifier.notify_activity_rescheduled.assert_called_once()
    recipients, payload = notifier.notify_activity_rescheduled.call_args.args
    assert recipients == [RECIPIENT]
    assert isinstance(payload, ActivityRescheduledPayload)
    assert payload.previous_start == FUTURE_START
    assert payload.previous_end == FUTURE_END
    assert payload.activity.start_datetime == new_start
    assert payload.activity.end_datetime == new_end
    assert payload.activity.title == "Feria Científica"


@pytest.mark.parametrize(
    "case",
    [
        "solo_cambia_titulo",
        "mismo_instante_otro_offset",
        "actividad_cancelada",
        "actividad_terminada",
    ],
)
@pytest.mark.anyio
async def test_update_activity_does_not_notify(case: str) -> None:
    """Verifica casos en los cuales la actualización de una actividad no debe generar notificación."""
    notifier = MagicMock(spec=NotificationService)
    provider = AsyncMock(return_value=[RECIPIENT])
    service = _make_service(notifier, provider)
    activity = _make_activity()
    new_start = FUTURE_START + timedelta(days=1)
    new_end = FUTURE_END + timedelta(days=1)

    if case == "solo_cambia_titulo":
        data = ActivityUpdate(title="Otro título")
    elif case == "mismo_instante_otro_offset":
        tz = timezone(timedelta(hours=-3))
        data = ActivityUpdate(
            start_datetime=FUTURE_START.astimezone(tz),
            end_datetime=FUTURE_END.astimezone(tz),
        )
    elif case == "actividad_cancelada":
        activity = _make_activity(activity_status=ActivityStatus.CANCELLED)
        data = ActivityUpdate(start_datetime=new_start, end_datetime=new_end)
    else:
        past_start = datetime(2020, 1, 1, 10, 0, tzinfo=UTC)
        past_end = datetime(2020, 1, 1, 12, 0, tzinfo=UTC)
        activity = _make_activity(start=past_start, end=past_end)
        data = ActivityUpdate(
            start_datetime=past_start + timedelta(days=1),
            end_datetime=past_end + timedelta(days=1),
        )

    response = await _run_update(service, activity, data)

    assert response.id_activity == ACTIVITY_ID
    notifier.notify_activity_rescheduled.assert_not_called()


@pytest.mark.anyio
async def test_update_activity_notification_failure_does_not_break_update() -> None:
    """Verifica que un fallo en el envío de notificaciones no impida la actualización."""
    notifier = MagicMock(spec=NotificationService)
    notifier.notify_activity_rescheduled.side_effect = RuntimeError("boom")
    service = _make_service(notifier, AsyncMock(return_value=[RECIPIENT]))

    response = await _run_update(
        service,
        _make_activity(),
        ActivityUpdate(
            start_datetime=FUTURE_START + timedelta(days=1),
            end_datetime=FUTURE_END + timedelta(days=1),
        ),
    )

    assert response.id_activity == ACTIVITY_ID


@pytest.mark.anyio
async def test_get_recipients_safely_returns_empty_when_provider_fails() -> None:
    """Verifica que si el proveedor de destinatarios lanza error se retorne lista vacía de forma segura."""
    service = _make_service(None, AsyncMock(side_effect=RuntimeError("boom")))
    assert await service._get_recipients_safely(ACTIVITY_ID) == []
    assert await _make_service(None, None)._get_recipients_safely(ACTIVITY_ID) == []


def test_update_endpoint_sends_reschedule_email(
    client: TestClient, memory_email_sender: InMemoryEmailSender
) -> None:
    """Verifica que el endpoint PATCH envíe el correo de reprogramación exitosamente."""
    new_start = FUTURE_START + timedelta(days=1)
    new_end = FUTURE_END + timedelta(days=1)

    with (
        patch(
            "app.modules.activities.repositories.activity_repository."
            "ActivityRepository.get_by_id",
            new_callable=AsyncMock,
            return_value=_make_activity(),
        ),
        patch(
            "app.modules.activities.repositories.activity_repository."
            "ActivityRepository.update",
            new_callable=AsyncMock,
            side_effect=lambda act: act,
        ),
    ):
        res = client.patch(
            f"/api/activities/{ACTIVITY_ID}",
            json={
                "start_datetime": new_start.isoformat(),
                "end_datetime": new_end.isoformat(),
            },
        )

    assert res.status_code == 200
    assert len(memory_email_sender.sent) == 1
    assert memory_email_sender.sent[0]["Subject"].startswith("Cambio de horario:")


@pytest.mark.anyio
async def test_cancel_activity_uses_snapshot_read_before_delete() -> None:
    """Verifica que la cancelación use la información del evento antes de eliminarlo de Google Calendar."""
    notifier = MagicMock(spec=NotificationService)
    provider = AsyncMock(return_value=[RECIPIENT])
    service = _make_service(notifier, provider)
    activity = _make_activity()
    update_status = AsyncMock()

    result = await _run_cancel(service, activity, update_status)

    assert result["status"] == "success"
    assert [c[0] for c in service.calendar_service.mock_calls] == [
        "get_event",
        "delete_event",
    ]
    update_status.assert_awaited_once_with(activity, ActivityStatus.CANCELLED)
    notifier.notify_activity_cancelled.assert_called_once()
    recipients, payload = notifier.notify_activity_cancelled.call_args.args
    assert recipients == [RECIPIENT]
    assert isinstance(payload, ActivityCancelledPayload)
    assert payload.activity.title == "Feria Científica"


@pytest.mark.anyio
async def test_cancel_activity_calendar_read_failure_uses_fallback_title() -> None:
    """Verifica que si la lectura en Calendar falla, la cancelación utilice el título de respaldo."""

    class _DnsError(Exception):
        """Error ajeno a OSError/RuntimeError/ValueError (p. ej. DNS o RefreshError)."""

    notifier = MagicMock(spec=NotificationService)
    provider = AsyncMock(return_value=[RECIPIENT])
    service = _make_service(notifier, provider)
    service.calendar_service.get_event.side_effect = _DnsError("sin DNS")
    activity = _make_activity()
    update_status = AsyncMock()

    result = await _run_cancel(service, activity, update_status)

    assert result["status"] == "success"
    service.calendar_service.delete_event.assert_called_once_with(ACTIVITY_ID)
    update_status.assert_awaited_once_with(activity, ActivityStatus.CANCELLED)
    _, payload = notifier.notify_activity_cancelled.call_args.args
    assert payload.activity.title == f"Actividad ({ActivityType.FAIR.value})"


@pytest.mark.parametrize(
    "case",
    ["ya_cancelada", "terminada", "sin_destinatarios", "proveedor_falla"],
)
@pytest.mark.anyio
async def test_cancel_activity_cancels_without_notifying(case: str) -> None:
    """Verifica casos en los cuales la actividad se cancela sin emitir notificación."""
    notifier = MagicMock(spec=NotificationService)
    provider = AsyncMock(return_value=[RECIPIENT])
    activity = _make_activity()
    if case == "ya_cancelada":
        activity = _make_activity(activity_status=ActivityStatus.CANCELLED)
    elif case == "terminada":
        activity = _make_activity(
            start=datetime(2020, 1, 1, 10, 0, tzinfo=UTC),
            end=datetime(2020, 1, 1, 12, 0, tzinfo=UTC),
        )
    elif case == "sin_destinatarios":
        provider = AsyncMock(return_value=[])
    else:
        provider = AsyncMock(side_effect=RuntimeError("boom"))
    service = _make_service(notifier, provider)
    update_status = AsyncMock()

    result = await _run_cancel(service, activity, update_status)

    assert result["status"] == "success"
    update_status.assert_awaited_once_with(activity, ActivityStatus.CANCELLED)
    notifier.notify_activity_cancelled.assert_not_called()
    if case == "ya_cancelada":
        service.calendar_service.get_event.assert_not_called()
        provider.assert_not_awaited()


@pytest.mark.anyio
async def test_cancel_activity_commit_failure_sends_nothing() -> None:
    """Verifica que un fallo de commit en base de datos impida el envío de notificaciones."""
    notifier = MagicMock(spec=NotificationService)
    service = _make_service(notifier, AsyncMock(return_value=[RECIPIENT]))
    update_status = AsyncMock(side_effect=RuntimeError("commit falló"))

    with pytest.raises(RuntimeError, match="commit falló"):
        await _run_cancel(service, _make_activity(), update_status)

    notifier.notify_activity_cancelled.assert_not_called()


def test_cancel_endpoint_email_failure_does_not_alter_response(
    client_failing_email: TestClient,
) -> None:
    """Verifica que un fallo en el emisor de correo no afecte la respuesta exitosa del endpoint DELETE."""
    with (
        patch(
            "app.modules.activities.repositories.activity_repository."
            "ActivityRepository.get_by_id",
            new_callable=AsyncMock,
            return_value=_make_activity(),
        ),
        patch(
            "app.modules.activities.repositories.activity_repository."
            "ActivityRepository.update_status",
            new_callable=AsyncMock,
        ),
    ):
        res = client_failing_email.delete(f"/api/activities/{ACTIVITY_ID}")

    assert res.status_code == 200
    assert res.json() == {
        "status": "success",
        "message": f"Actividad {ACTIVITY_ID} cancelada exitosamente.",
    }
