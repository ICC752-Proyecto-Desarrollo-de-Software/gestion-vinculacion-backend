import asyncio
from email.message import EmailMessage
from typing import Protocol

import aiosmtplib
from loguru import logger
from pydantic import SecretStr

from app.core.config import settings

MAX_SEND_ATTEMPTS = 3
RETRY_BASE_DELAY_SECONDS = 2.0


class EmailSender(Protocol):
    """Contrato de los emisores de correo."""

    async def send(self, messages: list[EmailMessage]) -> None:
        """Envía un lote de mensajes; nunca debe propagar errores de envío."""
        ...


def _is_transient(error: Exception) -> bool:
    """Indica si el error es transitorio (conexión o SMTP 4xx) y vale la pena reintentar."""
    if isinstance(error, aiosmtplib.SMTPRecipientsRefused):
        return bool(error.recipients) and 400 <= error.recipients[0].code < 500
    if isinstance(error, aiosmtplib.SMTPResponseException):
        return 400 <= error.code < 500
    return isinstance(error, OSError)


def _error_code(error: Exception) -> int | str:
    """Obtiene el código SMTP del error, o el nombre de su tipo si no lo tiene."""
    if isinstance(error, aiosmtplib.SMTPRecipientsRefused) and error.recipients:
        return error.recipients[0].code
    if isinstance(error, aiosmtplib.SMTPResponseException):
        return error.code
    return type(error).__name__


class SmtpEmailSender:
    """Emisor SMTP con una conexión por lote y reintentos para errores transitorios."""

    def __init__(
        self, host: str, port: int, username: str, password: SecretStr
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password

    async def _open(self) -> aiosmtplib.SMTP:
        """Abre la conexión, inicia TLS y autentica."""
        smtp = aiosmtplib.SMTP(hostname=self._host, port=self._port, start_tls=True)
        await smtp.connect()
        try:
            await smtp.login(self._username, self._password.get_secret_value())
        except BaseException:
            # Evita filtrar la conexión ya abierta si falla la autenticación.
            await self._close(smtp)
            raise
        return smtp

    async def _close(self, smtp: aiosmtplib.SMTP | None) -> None:
        """Cierra la conexión tolerando cualquier error."""
        if smtp is None:
            return
        try:
            await smtp.quit()
        except Exception:  # noqa: BLE001  # Cerrar es mejor esfuerzo: nunca debe fallar el envío
            logger.debug("Error al cerrar la conexión SMTP (ignorado)")

    async def send(self, messages: list[EmailMessage]) -> None:
        """Envía los mensajes en una sola conexión; registra los fallos sin lanzarlos."""
        smtp: aiosmtplib.SMTP | None = None
        try:
            for message in messages:
                for attempt in range(1, MAX_SEND_ATTEMPTS + 1):
                    try:
                        if smtp is None:
                            smtp = await self._open()
                        await smtp.send_message(message)
                        break
                    except Exception as error:  # noqa: BLE001  # Un fallo de correo nunca debe propagarse
                        # Nunca se registra el cuerpo ni la contraseña.
                        transient = _is_transient(error)
                        logger.warning(
                            "Fallo al enviar correo (asunto={}, destinatario={}, "
                            "código={}, intento={}/{}, transitorio={})",
                            message["Subject"],
                            message["To"],
                            _error_code(error),
                            attempt,
                            MAX_SEND_ATTEMPTS,
                            transient,
                        )
                        if isinstance(error, aiosmtplib.SMTPAuthenticationError):
                            # Credenciales inválidas: se aborta el lote completo.
                            return
                        if not transient:
                            break
                        # Se descarta la conexión: la próxima operación reconecta.
                        await self._close(smtp)
                        smtp = None
                        if attempt < MAX_SEND_ATTEMPTS:
                            await asyncio.sleep(RETRY_BASE_DELAY_SECONDS * attempt)
        except Exception:  # noqa: BLE001  # Un fallo de correo nunca debe propagarse
            logger.exception("Error inesperado en el emisor SMTP")
        finally:
            await self._close(smtp)


class LoggingEmailSender:
    """Emisor que solo registra los correos; se usa con EMAIL_ENABLED desactivado."""

    async def send(self, messages: list[EmailMessage]) -> None:
        for message in messages:
            logger.info(
                "Correo simulado (asunto={}, destinatario={})",
                message["Subject"],
                message["To"],
            )


def get_email_sender() -> EmailSender:
    """Fábrica del emisor: SMTP si el envío está habilitado, de lo contrario log."""
    if settings.EMAIL_ENABLED:
        return SmtpEmailSender(
            settings.SMTP_HOST,
            settings.SMTP_PORT,
            settings.SMTP_USER,
            settings.SMTP_PASSWORD,
        )
    return LoggingEmailSender()
