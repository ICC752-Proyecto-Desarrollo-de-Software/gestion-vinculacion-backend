"""Pruebas unitarias para la validación de configuraciones del servicio de notificaciones.

Valida que el esquema de configuración obligue la definición de credenciales SMTP
cuando el envío de correos electrónicos se encuentra habilitado.
"""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

EMAIL_KEYS = [
    "EMAIL_ENABLED",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "MAIL_FROM_NAME",
    "FRONTEND_URL",
]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Elimina las variables de entorno relacionadas con correo para asegurar un estado limpio."""
    for key in EMAIL_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_email_enabled_requires_smtp_credentials() -> None:
    """Valida que habilitar EMAIL_ENABLED sin parámetros SMTP obligatorios lance ValidationError."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, EMAIL_ENABLED=True)
