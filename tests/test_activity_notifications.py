"""Pruebas de los disparadores (c) cancelación y (d) cambio de horario de actividades."""

from datetime import UTC, datetime, timedelta, timezone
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
from app.modules.activities.schemas.activity_schema import ActivityUpdate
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

ACTIVITY_ID = "act-resched-1"
FUTURE_START = datetime(2030, 5, 10, 12, 0, tzinfo=UTC)
FUTURE_END = datetime(2030, 5, 10, 15, 0, tzinfo=UTC)
RECIPIENT = RecipientInfo(name="Ana Laborante", email="ana@ufromail.cl")


def _make_activity(
    start: datetime = FUTURE_START,
    end: datetime = FUTURE_END,
    activity_status: ActivityStatus = ActivityStatus.SCHEDULED,
) -> Activity:
    return Activity(
        id_activity=ACTIVITY_ID,
        activity_start_datetime=start,
        activity_end_datetime=end,
        activity_type=ActivityType.FAIR,
        activity_status=activity_status,
        activity_payment=20000,
        activity_id_coordinator=1,
    )


def _make_calendar_event() -> CalendarEventResponse:
    return CalendarEventResponse(
        id=ACTIVITY_ID,
        summary="Feria Científica",
        description="Feria anual",
        location="Gimnasio",
        start_time=FUTURE_START,
        end_time=FUTURE_END,
        attendees=[],
    )


def _make_service(notification_service, recipients_provider):
    calendar = MagicMock()
    calendar.update_event.return_value = _make_calendar_event()
    calendar.get_event.return_value = _make_calendar_event()
    return ActivityService(
        AsyncMock(),
        calendar,
        notification_service=notification_service,
        recipients_provider=recipients_provider,
    )


async def _run_update(service: ActivityService, activity: Activity, data):
    with (
        patch.object(service.repository, "get_by_id", return_value=activity),
        patch.object(service.repository, "update", side_effect=lambda act: act),
    ):
        return await service.update_activity(ACTIVITY_ID, data)


@pytest.mark.anyio
async def test_update_activity_reschedule_notifies_with_previous_times():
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
async def test_update_activity_does_not_notify(case):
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
async def test_update_activity_notification_failure_does_not_break_update():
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
async def test_get_recipients_safely_returns_empty_when_provider_fails():
    service = _make_service(None, AsyncMock(side_effect=RuntimeError("boom")))
    assert await service._get_recipients_safely(ACTIVITY_ID) == []
    assert await _make_service(None, None)._get_recipients_safely(ACTIVITY_ID) == []


def test_update_endpoint_sends_reschedule_email(memory_email_sender):
    app.dependency_overrides[coordinator_guard] = lambda: FirebaseUserSchema(
        uid="coord-uid",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )
    app.dependency_overrides[get_db] = lambda: AsyncMock()
    calendar = MagicMock()
    calendar.update_event.return_value = _make_calendar_event()
    app.dependency_overrides[get_calendar_service] = lambda: calendar

    async def _provider(activity_id: str) -> list[RecipientInfo]:
        return [RECIPIENT]

    async def _get_provider():
        return _provider

    app.dependency_overrides[get_activity_recipients_provider] = _get_provider
    app.dependency_overrides[get_email_sender] = lambda: memory_email_sender

    new_start = FUTURE_START + timedelta(days=1)
    new_end = FUTURE_END + timedelta(days=1)
    try:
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
            res = TestClient(app).patch(
                f"/api/activities/{ACTIVITY_ID}",
                json={
                    "start_datetime": new_start.isoformat(),
                    "end_datetime": new_end.isoformat(),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert res.status_code == 200
    assert len(memory_email_sender.sent) == 1
    assert memory_email_sender.sent[0]["Subject"].startswith("Cambio de horario:")


async def _run_cancel(service: ActivityService, activity: Activity, update_status):
    with (
        patch.object(service.repository, "get_by_id", return_value=activity),
        patch.object(service.repository, "update_status", update_status),
    ):
        return await service.cancel_activity(ACTIVITY_ID)


@pytest.mark.anyio
async def test_cancel_activity_uses_snapshot_read_before_delete():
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
async def test_cancel_activity_calendar_read_failure_uses_fallback_title():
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
async def test_cancel_activity_cancels_without_notifying(case):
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
async def test_cancel_activity_commit_failure_sends_nothing():
    notifier = MagicMock(spec=NotificationService)
    service = _make_service(notifier, AsyncMock(return_value=[RECIPIENT]))
    update_status = AsyncMock(side_effect=RuntimeError("commit falló"))

    with pytest.raises(RuntimeError, match="commit falló"):
        await _run_cancel(service, _make_activity(), update_status)

    notifier.notify_activity_cancelled.assert_not_called()


def test_cancel_endpoint_email_failure_does_not_alter_response(failing_email_sender):
    app.dependency_overrides[coordinator_guard] = lambda: FirebaseUserSchema(
        uid="coord-uid",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )
    app.dependency_overrides[get_db] = lambda: AsyncMock()
    calendar = MagicMock()
    calendar.get_event.return_value = _make_calendar_event()
    app.dependency_overrides[get_calendar_service] = lambda: calendar

    async def _provider(activity_id: str) -> list[RecipientInfo]:
        return [RECIPIENT]

    async def _get_provider():
        return _provider

    app.dependency_overrides[get_activity_recipients_provider] = _get_provider
    app.dependency_overrides[get_email_sender] = lambda: failing_email_sender

    try:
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
            res = TestClient(app).delete(f"/api/activities/{ACTIVITY_ID}")
    finally:
        app.dependency_overrides.clear()

    assert res.status_code == 200
    assert res.json() == {
        "status": "success",
        "message": f"Actividad {ACTIVITY_ID} cancelada exitosamente.",
    }
