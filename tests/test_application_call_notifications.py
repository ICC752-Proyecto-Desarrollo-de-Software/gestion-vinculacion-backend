from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.application_call.models.application_call_model import (
    ApplicationCall,
    CallStatus,
)
from app.modules.application_call.schemas.application_call_schema import (
    ApplicationCallCreate,
)
from app.modules.application_call.services.application_call_service import (
    ApplicationCallService,
)
from app.shared.notifications.schemas.notification_schema import (
    CallOpenedPayload,
    RecipientInfo,
)
from app.shared.notifications.services.notification_service import (
    NotificationService,
)

REPO_PATH = (
    "app.modules.application_call.services.application_call_service"
    ".application_call_repository"
)


@pytest.fixture
def mock_session():
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    return session


@pytest.fixture
def activity():
    start = datetime.now(UTC) + timedelta(days=2)
    return Activity(
        id_activity="act-001",
        activity_start_datetime=start,
        activity_end_datetime=start + timedelta(hours=2),
        activity_type=ActivityType.FAIR,
        activity_status=ActivityStatus.SCHEDULED,
        activity_payment=5000,
        activity_id_coordinator=1,
    )


def _staff(name: str, email: str | None, with_user: bool = True) -> MagicMock:
    staff = MagicMock()
    staff.id_staff = 1
    if with_user:
        staff.user = MagicMock(
            user_name=name.split()[0],
            user_lastname=name.split()[1],
            user_email=email,
        )
    else:
        staff.user = None
    return staff


def _call_with_degrees(degree_names: list[str]) -> MagicMock:
    call = MagicMock(spec=ApplicationCall)
    call.id_call = 1
    call.call_id_activity = "act-001"
    call.call_status = CallStatus.OPEN
    call.call_created_at = MagicMock()
    degrees = []
    for index, degree_name in enumerate(degree_names, start=1):
        link = MagicMock()
        link.call_degree_id_degree = index
        link.degree = MagicMock(degree_name=degree_name)
        degrees.append(link)
    call.degrees = degrees
    return call


def _configure_repo(mock_repo, activity, call, eligible):
    mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
    mock_repo.get_degrees_by_ids = AsyncMock(return_value=[MagicMock(id_degree=1)])
    mock_repo.create_call = AsyncMock(return_value=call)
    mock_repo.create_call_degree = AsyncMock()
    mock_repo.get_call_by_id = AsyncMock(return_value=call)
    mock_repo.count_applications_by_call = AsyncMock(return_value={})
    mock_repo.get_eligible_staff_by_degree_ids = eligible


@pytest.mark.anyio
@pytest.mark.parametrize(
    "degree_ids, expected_query_arg, expected_degree_names",
    [
        ([1], [1], ["Ing. Civil Informática"]),
        ([], None, []),
    ],
)
async def test_create_call_notifies_eligible_staff(
    mock_session, activity, degree_ids, expected_query_arg, expected_degree_names
):
    notification_service = MagicMock(spec=NotificationService)
    calendar = MagicMock()
    calendar.get_event.return_value = MagicMock(
        summary="Feria Científica", description="Descripción", location="Campus"
    )
    service = ApplicationCallService(mock_session, calendar, notification_service)
    eligible = AsyncMock(
        return_value=[
            _staff("Estudiante Laborante", "laborante@ufromail.cl"),
            _staff("Sin Usuario", None, with_user=False),
        ]
    )
    call = _call_with_degrees(expected_degree_names)
    data = ApplicationCallCreate(activity_id="act-001", degree_ids=degree_ids)

    with patch(REPO_PATH) as mock_repo:
        _configure_repo(mock_repo, activity, call, eligible)
        await service.create_call(data)

    eligible.assert_any_await(mock_session, expected_query_arg)
    notification_service.notify_call_opened.assert_called_once()
    recipients, payload = notification_service.notify_call_opened.call_args.args
    assert recipients == [
        RecipientInfo(name="Estudiante Laborante", email="laborante@ufromail.cl")
    ]
    assert isinstance(payload, CallOpenedPayload)
    assert payload.degree_names == expected_degree_names
    assert payload.activity.title == "Feria Científica"


class _DnsError(Exception):
    """Error ajeno a OSError/RuntimeError/ValueError (p. ej. DNS o RefreshError)."""


@pytest.mark.anyio
@pytest.mark.parametrize(
    "calendar_error", [RuntimeError("Calendar caído"), _DnsError("sin DNS")]
)
async def test_create_call_calendar_failure_uses_fallback_title(
    mock_session, activity, calendar_error
):
    notification_service = MagicMock(spec=NotificationService)
    calendar = MagicMock()
    calendar.get_event.side_effect = calendar_error
    service = ApplicationCallService(mock_session, calendar, notification_service)
    eligible = AsyncMock(return_value=[_staff("Estudiante Laborante", "a@ufromail.cl")])
    data = ApplicationCallCreate(activity_id="act-001", degree_ids=[])

    with patch(REPO_PATH) as mock_repo:
        _configure_repo(mock_repo, activity, _call_with_degrees([]), eligible)
        await service.create_call(data)

    _, payload = notification_service.notify_call_opened.call_args.args
    assert payload.activity.title == "Actividad (feria)"
    assert payload.activity.description == ""
    assert payload.activity.location == ""


@pytest.mark.anyio
async def test_create_call_recipient_query_failure_does_not_break_response(
    mock_session, activity
):
    notification_service = MagicMock(spec=NotificationService)
    service = ApplicationCallService(mock_session, MagicMock(), notification_service)
    eligible = AsyncMock(side_effect=RuntimeError("fallo de BD"))
    data = ApplicationCallCreate(activity_id="act-001", degree_ids=[])

    with patch(REPO_PATH) as mock_repo:
        _configure_repo(mock_repo, activity, _call_with_degrees([]), eligible)
        result = await service.create_call(data)

    assert result.id_call == 1
    notification_service.notify_call_opened.assert_not_called()
