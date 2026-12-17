import sys
from collections.abc import Generator
from email.message import EmailMessage

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Registra marcadores personalizados de la suite de pruebas."""
    config.addinivalue_line(
        "markers",
        "integration: pruebas de integración contra PostgreSQL real y Alembic",
    )


@pytest.fixture(autouse=True)
def reset_dependency_overrides() -> Generator[None]:
    """Limpia app.dependency_overrides tras cada test si app.main fue importado."""
    try:
        yield
    finally:
        main_mod = sys.modules.get("app.main")
        if main_mod is not None:
            app_obj = getattr(main_mod, "app", None)
            if app_obj is not None and hasattr(app_obj, "dependency_overrides"):
                app_obj.dependency_overrides.clear()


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
