from typing import Self

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    """Configuración global de la aplicación leída desde variables de entorno o archivo .env."""

    # Proyecto
    PROJECT_NAME: str = "Gestión Vinculación Backend"
    PROJECT_PORT: int = 8000

    # Firebase
    FIREBASE_CREDENTIALS_PATH: str = "./firebase-adminsdk.json"

    # PostgreSQL Database
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "gestion_vinculacion_db"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432

    # Google Calendar API
    GOOGLE_CALENDAR_ID: str = "primary"
    GOOGLE_CALENDAR_CREDENTIALS_PATH: str | None = None
    GOOGLE_CALENDAR_TIMEOUT: float = 20.0
    GOOGLE_CALENDAR_WEBHOOK_SECRET: SecretStr | None = None
    GOOGLE_CALENDAR_WEBHOOK_URL: str | None = None

    # Correo (notificaciones)
    EMAIL_ENABLED: bool = False
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: SecretStr | None = None
    MAIL_FROM_NAME: str = "Vinculación Temprana UFRO"
    FRONTEND_URL: str = "http://localhost:3000"

    COORDINATOR_VALID_EMAIL: str = "@ufrontera.cl"
    STUDENT_STAFF_VALID_EMAIL: str = "@ufromail.cl"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def _check_smtp_when_enabled(self) -> Self:
        """Exige credenciales SMTP cuando el envío de correos está habilitado."""
        if self.EMAIL_ENABLED and (not self.SMTP_USER or not self.SMTP_PASSWORD):
            raise ValueError(
                "SMTP_USER y SMTP_PASSWORD son obligatorios cuando EMAIL_ENABLED es verdadero"
            )
        return self

    @model_validator(mode="after")
    def _check_calendar_webhook_secret(self) -> Self:
        """Exige secreto de webhook no vacío cuando GOOGLE_CALENDAR_WEBHOOK_URL está activo."""
        if self.GOOGLE_CALENDAR_WEBHOOK_URL and (
            not self.GOOGLE_CALENDAR_WEBHOOK_SECRET
            or not self.GOOGLE_CALENDAR_WEBHOOK_SECRET.get_secret_value().strip()
        ):
            raise ValueError(
                "GOOGLE_CALENDAR_WEBHOOK_SECRET es obligatorio cuando GOOGLE_CALENDAR_WEBHOOK_URL está configurado"
            )
        return self

    @property
    def database_url(self) -> URL:
        """Construye y devuelve la URL de conexión a la base de datos PostgreSQL."""
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        )


settings = Settings()
