"""Pruebas unitarias para NotificationService y el encolamiento de tareas en segundo plano.

Valida la deduplicación de destinatarios, tolerancia a cabeceras corruptas, manejo de listas
vacías, cabecera Reply-To opcional y resiliencia ante excepciones del emisor.
"""

from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi import BackgroundTasks

from app.core.config import settings
from app.shared.notifications.schemas.notification_schema import (
    ActivityCancelledPayload,
    ActivityInfo,
    ActivityInvitationPayload,
    CallOpenedPayload,
    RecipientInfo,
    StaffAssignedPayload,
)
from app.shared.notifications.services.notification_service import NotificationService
from tests.conftest import FailingEmailSender, InMemoryEmailSender


def _payload(
    coordinator_email: str | None = "coord@ufrontera.cl",
) -> ActivityCancelledPayload:
    """Construye un payload de actividad cancelada para pruebas."""
    return ActivityCancelledPayload(
        activity=ActivityInfo(
            title="Feria vocacional",
            activity_type="Feria",
            start_datetime=datetime(2026, 11, 10, 9, 0),
            end_datetime=datetime(2026, 11, 10, 11, 0),
            coordinator_email=coordinator_email,
        )
    )


@pytest.mark.anyio
async def test_notify_builds_one_message_per_unique_recipient(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que se genere exactamente un mensaje por destinatario único insensible a mayúsculas."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)
    recipients = [
        RecipientInfo(name="Ana", email="a@x.cl"),
        RecipientInfo(name="Ana", email="A@x.cl"),
        RecipientInfo(name="Beto", email="b@x.cl"),
    ]

    service.notify_activity_cancelled(recipients, _payload())

    assert len(background_tasks.tasks) == 1
    await background_tasks()
    assert len(memory_email_sender.sent) == 2
    for message, email in zip(memory_email_sender.sent, ["a@x.cl", "b@x.cl"]):
        assert message.get_content_type() == "multipart/alternative"
        assert email in message["To"]
        assert message["Reply-To"] == "coord@ufrontera.cl"


@pytest.mark.anyio
async def test_notify_bad_recipient_does_not_drop_the_others(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que un destinatario con caracteres inválidos de cabecera no interrumpa al resto."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)
    recipients = [
        RecipientInfo(name="Ana", email="a@x.cl"),
        RecipientInfo(name="Mala\nCabecera", email="mala@x.cl"),
        RecipientInfo(name="Beto", email="b@x.cl"),
    ]

    service.notify_activity_cancelled(recipients, _payload())
    await background_tasks()

    assert [m["To"] for m in memory_email_sender.sent] == [
        "Ana <a@x.cl>",
        "Beto <b@x.cl>",
    ]


@pytest.mark.anyio
async def test_notify_without_recipients_enqueues_nothing(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que listas vacías o destinatarios sin correo no encolen tareas."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)

    service.notify_activity_cancelled([], _payload())
    service.notify_activity_cancelled([RecipientInfo(name="X", email="")], _payload())

    assert background_tasks.tasks == []


@pytest.mark.anyio
async def test_reply_to_omitted_without_coordinator_email(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que la cabecera Reply-To se omita si el coordinador no registra correo."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)

    service.notify_activity_cancelled(
        [RecipientInfo(name="Ana", email="a@x.cl")], _payload(None)
    )
    await background_tasks()

    assert memory_email_sender.sent[0]["Reply-To"] is None


@pytest.mark.anyio
async def test_sender_failure_does_not_raise(
    failing_email_sender: FailingEmailSender,
) -> None:
    """Valida que errores en la emisión del correo no escalen hacia la invocación principal."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, failing_email_sender)

    service.notify_activity_cancelled(
        [RecipientInfo(name="Ana", email="a@x.cl")], _payload()
    )
    await background_tasks()


@pytest.mark.anyio
async def test_enqueue_never_raises(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que encolar notificaciones no lance excepciones incluso con payload nulo."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)

    service.notify_activity_cancelled([RecipientInfo(name="Ana", email="a@x.cl")], None)

    assert background_tasks.tasks == []


@pytest.mark.anyio
async def test_notify_staff_assigned_attaches_icalendar_mime_part(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que la asignación de staff adjunte la parte MIME text/calendar con method=PUBLISH."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)
    payload = StaffAssignedPayload(
        activity=ActivityInfo(
            title="Taller Robótica",
            activity_id="act-456",
            activity_type="Taller",
            start_datetime=datetime(2026, 11, 10, 9, 0),
            end_datetime=datetime(2026, 11, 10, 11, 0),
            coordinator_email="coord@ufrontera.cl",
            coordinator_name="Coordinador Taller",
        ),
        via_call=True,
    )
    recipients = [RecipientInfo(name="Laborante", email="laborante@ufromail.cl")]

    service.notify_staff_assigned(recipients, payload)
    await background_tasks()

    assert len(memory_email_sender.sent) == 1
    msg = memory_email_sender.sent[0]
    # Al tener multipart/alternative y un attachment, el mensaje raíz es multipart/mixed
    assert msg.get_content_type() == "multipart/mixed"

    calendar_parts = [
        part for part in msg.walk() if part.get_content_type() == "text/calendar"
    ]
    assert len(calendar_parts) == 1
    cal_part = calendar_parts[0]
    assert cal_part.get_param("method") == "PUBLISH"
    assert (cal_part.get_content_charset() or "").lower() == "utf-8"
    assert cal_part.get_filename() == "invitacion.ics"
    assert cal_part.get_content_disposition() == "inline"

    content_bytes = cal_part.get_payload(decode=True)
    text = content_bytes.decode("utf-8")
    assert "BEGIN:VCALENDAR" in text
    assert "METHOD:PUBLISH" in text
    assert "PARTSTAT=" not in text
    assert "RSVP=" not in text
    assert "UID:act-456@vinculacion.ufrontera.cl" in text
    assert "SUMMARY:Taller Robótica" in text


@pytest.mark.anyio
async def test_notify_other_payloads_do_not_attach_calendar(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que notificaciones distintas a StaffAssignedPayload no adjunten text/calendar."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)
    payload = CallOpenedPayload(
        activity=ActivityInfo(
            title="Convocatoria Abierta",
            activity_type="Feria",
            start_datetime=datetime(2026, 11, 10, 9, 0),
            end_datetime=datetime(2026, 11, 10, 11, 0),
        ),
        degree_names=["Informática"],
    )
    recipients = [RecipientInfo(name="Laborante", email="laborante@ufromail.cl")]

    service.notify_call_opened(recipients, payload)
    await background_tasks()

    assert len(memory_email_sender.sent) == 1
    msg = memory_email_sender.sent[0]
    assert msg.get_content_type() == "multipart/alternative"
    calendar_parts = [
        part for part in msg.walk() if part.get_content_type() == "text/calendar"
    ]
    assert len(calendar_parts) == 0


@pytest.mark.anyio
async def test_notify_activity_invitation_sends_one_plain_message_per_recipient(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que la invitación genere un mensaje por destinatario único, con Reply-To y sin text/calendar."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)
    payload = ActivityInvitationPayload(
        activity=ActivityInfo(
            title="Taller Invitado",
            activity_id="act-inv",
            activity_type="Taller",
            start_datetime=datetime(2026, 11, 10, 9, 0),
            end_datetime=datetime(2026, 11, 10, 11, 0),
            coordinator_email="coord@ufrontera.cl",
        )
    )
    recipients = [
        RecipientInfo(name="Ana", email="a@x.cl"),
        RecipientInfo(name="Ana", email="A@x.cl"),
        RecipientInfo(name="Beto", email="b@x.cl"),
    ]

    service.notify_activity_invitation(recipients, payload)

    assert len(background_tasks.tasks) == 1
    await background_tasks()
    assert len(memory_email_sender.sent) == 2
    for message, email in zip(memory_email_sender.sent, ["a@x.cl", "b@x.cl"]):
        assert email in message["To"]
        assert message["Reply-To"] == "coord@ufrontera.cl"
        assert message.get_content_type() == "multipart/alternative"
        assert not [
            part
            for part in message.walk()
            if part.get_content_type() == "text/calendar"
        ]


@pytest.mark.anyio
async def test_notify_staff_assigned_fallback_on_ical_error(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que si ICalendarService falla, el correo de asignación se envíe igual con texto y HTML."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)
    payload = StaffAssignedPayload(
        activity=ActivityInfo(
            title="Taller Fallo",
            activity_id="act-err",
            activity_type="Taller",
            start_datetime=datetime(2026, 11, 10, 9, 0),
            end_datetime=datetime(2026, 11, 10, 11, 0),
        ),
        via_call=False,
    )
    recipients = [RecipientInfo(name="Laborante", email="laborante@ufromail.cl")]

    with patch(
        "app.shared.calendar.services.ical_service.ICalendarService.build_event_ics",
        side_effect=RuntimeError("Simulated iCal error"),
    ):
        service.notify_staff_assigned(recipients, payload)
        await background_tasks()

    assert len(memory_email_sender.sent) == 1
    msg = memory_email_sender.sent[0]
    # No se adjuntó calendar, pero el correo con texto y HTML se envió intacto
    assert msg.get_content_type() == "multipart/alternative"
    calendar_parts = [
        part for part in msg.walk() if part.get_content_type() == "text/calendar"
    ]
    assert len(calendar_parts) == 0
    assert "Taller Fallo" in msg.as_string()


@pytest.mark.anyio
async def test_notify_staff_assigned_uses_smtp_user_as_organizer_fallback(
    memory_email_sender: InMemoryEmailSender,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valida que si falta coordinator_email, ORGANIZER use settings.SMTP_USER."""
    monkeypatch.setattr(settings, "SMTP_USER", "notificaciones@ufrontera.cl")
    monkeypatch.setattr(settings, "MAIL_FROM_NAME", "Vinculación Temprana UFRO")

    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)
    payload = StaffAssignedPayload(
        activity=ActivityInfo(
            title="Charla Sin Coord",
            activity_id="act-fallback",
            activity_type="Charla",
            start_datetime=datetime(2026, 11, 10, 9, 0),
            end_datetime=datetime(2026, 11, 10, 11, 0),
            coordinator_email=None,
            coordinator_name=None,
        ),
        via_call=False,
    )
    recipients = [RecipientInfo(name="Laborante", email="laborante@ufromail.cl")]

    service.notify_staff_assigned(recipients, payload)
    await background_tasks()

    assert len(memory_email_sender.sent) == 1
    cal_part = next(
        part
        for part in memory_email_sender.sent[0].walk()
        if part.get_content_type() == "text/calendar"
    )
    unfolded = cal_part.get_payload(decode=True).decode("utf-8").replace("\r\n ", "")
    assert (
        'ORGANIZER;CN="Vinculación Temprana UFRO":mailto:notificaciones@ufrontera.cl\r\n'
        in unfolded
    )


@pytest.mark.anyio
async def test_notify_staff_assigned_propagates_sequence(
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que el campo sequence de ActivityInfo se propague al evento iCalendar."""
    background_tasks = BackgroundTasks()
    service = NotificationService(background_tasks, memory_email_sender)
    payload = StaffAssignedPayload(
        activity=ActivityInfo(
            title="Taller Actualizado",
            activity_id="act-seq-2",
            activity_type="Taller",
            start_datetime=datetime(2026, 11, 10, 9, 0),
            end_datetime=datetime(2026, 11, 10, 11, 0),
            coordinator_email="coord@ufrontera.cl",
            sequence=2,
        ),
        via_call=True,
    )
    recipients = [RecipientInfo(name="Laborante", email="laborante@ufromail.cl")]

    service.notify_staff_assigned(recipients, payload)
    await background_tasks()

    cal_part = next(
        part
        for part in memory_email_sender.sent[0].walk()
        if part.get_content_type() == "text/calendar"
    )
    text = cal_part.get_payload(decode=True).decode("utf-8")
    assert "SEQUENCE:2\r\n" in text
