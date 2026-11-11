"""Pruebas unitarias para los emisores de correo SMTP y Logging.

Valida el comportamiento asíncrono de reintentos ante fallos transitorios, omisión de fallos
permanentes, protección de credenciales en logs y control de aborto de lotes.
"""

from email.message import EmailMessage
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiosmtplib import (
    SMTPAuthenticationError,
    SMTPResponseException,
    SMTPServerDisconnected,
)
from loguru import logger
from pydantic import SecretStr

from app.shared.notifications.services import email_sender_service as module
from app.shared.notifications.services.email_sender_service import (
    MAX_SEND_ATTEMPTS,
    LoggingEmailSender,
    SmtpEmailSender,
)

PASSWORD = "app-pass-123"
BODY = "cuerpo-secreto-del-mensaje"


def _message(to: str = "a@ufromail.cl") -> EmailMessage:
    """Construye un mensaje de correo básico para pruebas."""
    message = EmailMessage()
    message["Subject"] = "Asunto de prueba"
    message["To"] = to
    message.set_content(BODY)
    return message


def _sender() -> SmtpEmailSender:
    """Instancia un cliente SmtpEmailSender con parámetros simulados."""
    return SmtpEmailSender("smtp.test", 587, "user@test", SecretStr(PASSWORD))


def _smtp_mock(**send_kwargs: object) -> tuple[MagicMock, MagicMock]:
    """Genera mocks de clase e instancia para aiosmtplib.SMTP."""
    instance = MagicMock()
    instance.connect = AsyncMock()
    instance.login = AsyncMock()
    instance.send_message = AsyncMock(**send_kwargs)
    instance.quit = AsyncMock()
    return MagicMock(return_value=instance), instance


@pytest.mark.anyio
@pytest.mark.parametrize(
    "error", [SMTPResponseException(451, "later"), SMTPServerDisconnected("bye")]
)
async def test_smtp_retries_transient_errors(error: Exception) -> None:
    """Valida que SMTP reintente ante errores transitorios y se rinda tras agotar reintentos."""
    # Se recupera: falla una vez y luego envía
    smtp_class, instance = _smtp_mock(side_effect=[error, None])
    sleep = AsyncMock()
    with (
        patch.object(module.aiosmtplib, "SMTP", smtp_class),
        patch.object(module.asyncio, "sleep", sleep),
    ):
        await _sender().send([_message()])
    assert instance.send_message.await_count == 2
    assert sleep.await_count == 1
    if isinstance(error, SMTPServerDisconnected):
        assert instance.connect.await_count == 2

    # Se rinde: siempre falla y no lanza
    smtp_class, instance = _smtp_mock(side_effect=error)
    sleep = AsyncMock()
    with (
        patch.object(module.aiosmtplib, "SMTP", smtp_class),
        patch.object(module.asyncio, "sleep", sleep),
    ):
        await _sender().send([_message()])
    assert instance.send_message.await_count == MAX_SEND_ATTEMPTS


@pytest.mark.anyio
async def test_smtp_permanent_error_skips_to_next() -> None:
    """Valida que un error permanente descarte el correo actual y prosiga con el siguiente."""
    smtp_class, instance = _smtp_mock(
        side_effect=[SMTPResponseException(550, "no such user"), None]
    )
    sleep = AsyncMock()
    with (
        patch.object(module.aiosmtplib, "SMTP", smtp_class),
        patch.object(module.asyncio, "sleep", sleep),
    ):
        await _sender().send([_message("a@ufromail.cl"), _message("b@ufromail.cl")])
    assert instance.send_message.await_count == 2
    sleep.assert_not_awaited()
    assert instance.send_message.await_args_list[1].args[0]["To"] == "b@ufromail.cl"


@pytest.mark.anyio
async def test_smtp_logs_never_include_password_or_body() -> None:
    """Valida que los logs nunca expongan contraseñas o el cuerpo del mensaje confidencial."""
    smtp_class, instance = _smtp_mock()
    instance.login = AsyncMock(side_effect=SMTPAuthenticationError(535, "bad"))
    records: list[str] = []
    sink_id = logger.add(lambda m: records.append(str(m)), level="DEBUG")
    try:
        with (
            patch.object(module.aiosmtplib, "SMTP", smtp_class),
            patch.object(module.asyncio, "sleep", AsyncMock()),
        ):
            await _sender().send([_message()])
    finally:
        logger.remove(sink_id)
    output = "".join(records)
    assert "535" in output
    assert PASSWORD not in output
    assert BODY not in output


@pytest.mark.anyio
async def test_logging_sender_logs_subject_and_recipient() -> None:
    """Valida que LoggingEmailSender registre asunto y destinatario sin cuerpo en nivel INFO."""
    records: list[str] = []
    sink_id = logger.add(lambda m: records.append(str(m)), level="INFO")
    try:
        await LoggingEmailSender().send([_message()])
    finally:
        logger.remove(sink_id)
    output = "".join(records)
    assert "Asunto de prueba" in output
    assert "a@ufromail.cl" in output
    assert BODY not in output


@pytest.mark.anyio
async def test_smtp_auth_failure_aborts_batch_and_closes_connection() -> None:
    """Valida que un fallo de autenticación aborte el lote completo y cierre la conexión."""
    smtp_class, instance = _smtp_mock()
    instance.login = AsyncMock(side_effect=SMTPAuthenticationError(535, "bad"))
    sleep = AsyncMock()
    with (
        patch.object(module.aiosmtplib, "SMTP", smtp_class),
        patch.object(module.asyncio, "sleep", sleep),
    ):
        await _sender().send([_message("a@ufromail.cl"), _message("b@ufromail.cl")])
    assert instance.login.await_count == 1
    instance.send_message.assert_not_awaited()
    instance.quit.assert_awaited()
    sleep.assert_not_awaited()
