from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuración global de la aplicación leída desde variables de entorno o archivo .env."""

    # Proyecto
    PROJECT_NAME: str = "Gestión Vinculación Backend"
    
    # Firebase
    FIREBASE_CREDENTIALS_PATH: str
    
    # DATABASE_URL: str

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()