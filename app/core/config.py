from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración global de la aplicación leída desde variables de entorno o archivo .env."""

    # Proyecto
    PROJECT_NAME: str = "Gestión Vinculación Backend"
    PROJECT_PORT: int = 8000

    # Firebase
    FIREBASE_CREDENTIALS_PATH: str = "./firebase-adminsdk.json"

    # Google Calendar API
    GOOGLE_CALENDAR_ID: str = "primary"
    GOOGLE_CALENDAR_CREDENTIALS_PATH: str | None = None

    # DATABASE_URL: str

    COORDINATOR_VALID_EMAIL: str = "@ufrontera.cl"
    STUDENT_STAFF_VALID_EMAIL: str = "@ufromail.cl"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
