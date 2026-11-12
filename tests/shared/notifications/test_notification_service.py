"""Pruebas unitarias para NotificationService y el encolamiento de tareas en segundo plano.

Valida la deduplicación de destinatarios, tolerancia a cabeceras corruptas, manejo de listas
vacías, cabecera Reply-To opcional y resiliencia ante excepciones del emisor.
"""

from datetime import datetime

import pytest
from fastapi import BackgroundTasks

from app.shared.notifications.schemas.notification_schema import (
    ActivityCancelledPayload,
    ActivityInfo,
    RecipientInfo,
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
