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
def _clean_env(monkeypatch):
    for key in EMAIL_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_email_enabled_requires_smtp_credentials():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, EMAIL_ENABLED=True)
