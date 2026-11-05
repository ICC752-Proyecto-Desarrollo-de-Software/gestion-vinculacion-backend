from email.message import EmailMessage

import pytest


class InMemoryEmailSender:
    """Emisor falso que acumula los mensajes en memoria."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, messages: list[EmailMessage]) -> None:
        self.sent.extend(messages)


class FailingEmailSender:
    """Emisor falso cuyo envío siempre lanza una excepción."""

    async def send(self, messages: list[EmailMessage]) -> None:
        raise RuntimeError("fallo simulado del emisor")


@pytest.fixture
def memory_email_sender() -> InMemoryEmailSender:
    return InMemoryEmailSender()


@pytest.fixture
def failing_email_sender() -> FailingEmailSender:
    return FailingEmailSender()
