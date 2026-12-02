"""Pruebas de los constructores compartidos de notificaciones (application_call)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.modules.activities.models.activity_model import ActivityType
from app.modules.application_call.services.notification_builder_service import (
    build_activity_info,
    recipient_from_staff,
)


def _make_activity(coordinator_user: object | None = None) -> SimpleNamespace:
    start = datetime.now(UTC) + timedelta(days=1)
    coordinator = (
        SimpleNamespace(user=coordinator_user) if coordinator_user is not None else None
    )
    return SimpleNamespace(
        id_activity="act-1",
        activity_type=ActivityType.FAIR,
        activity_start_datetime=start,
        activity_end_datetime=start + timedelta(hours=2),
        activity_hourly_payment=5000,
        coordinator=coordinator,
    )


def _make_staff(user: object | None) -> SimpleNamespace:
    return SimpleNamespace(user=user)


def test_recipient_from_staff_without_user_returns_none() -> None:
    assert recipient_from_staff(_make_staff(None)) is None


def test_recipient_from_staff_without_email_returns_none() -> None:
    user = SimpleNamespace(user_name="Ana", user_lastname="Perez", user_email="")
    assert recipient_from_staff(_make_staff(user)) is None


def test_recipient_from_staff_builds_full_name() -> None:
    user = SimpleNamespace(
        user_name="Ana", user_lastname="Perez", user_email="ana@ufromail.cl"
    )

    recipient = recipient_from_staff(_make_staff(user))

    assert recipient is not None
    assert recipient.name == "Ana Perez"
    assert recipient.email == "ana@ufromail.cl"


def test_build_activity_info_uses_calendar_event() -> None:
    calendar = MagicMock()
    calendar.get_event.return_value = SimpleNamespace(
        summary="Feria", description="Detalle", location="Campus"
    )
    activity = _make_activity()

    info = build_activity_info(activity, calendar)

    calendar.get_event.assert_called_once_with("act-1")
    assert info.title == "Feria"
    assert info.description == "Detalle"
    assert info.location == "Campus"
    assert info.activity_id == "act-1"
    assert info.activity_type == ActivityType.FAIR.value
    assert info.start_datetime == activity.activity_start_datetime
    assert info.end_datetime == activity.activity_end_datetime
    assert info.hourly_payment == 5000


def test_build_activity_info_falls_back_when_calendar_fails() -> None:
    calendar = MagicMock()
    calendar.get_event.side_effect = RuntimeError("sin red")

    info = build_activity_info(_make_activity(), calendar)

    assert info.title == f"Actividad ({ActivityType.FAIR.value})"
    assert info.description == ""
    assert info.location == ""


def test_build_activity_info_without_calendar_service() -> None:
    info = build_activity_info(_make_activity(), None)

    assert info.title == f"Actividad ({ActivityType.FAIR.value})"
    assert info.description == ""
    assert info.location == ""


def test_build_activity_info_takes_coordinator_from_activity() -> None:
    coordinator_user = SimpleNamespace(
        user_name="Luis", user_lastname="Soto", user_email="luis@ufro.cl"
    )

    info = build_activity_info(_make_activity(coordinator_user), None)

    assert info.coordinator_name == "Luis Soto"
    assert info.coordinator_email == "luis@ufro.cl"


def test_build_activity_info_without_coordinator() -> None:
    info = build_activity_info(_make_activity(), None)

    assert info.coordinator_name is None
    assert info.coordinator_email is None
