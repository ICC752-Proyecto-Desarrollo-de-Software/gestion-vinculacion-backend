from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

class Settings(BaseSettings):
    """Configuración global de la aplicación leída desde variables de entorno o archivo .env."""

    # Proyecto
    PROJECT_NAME: str = "Gestión Vinculación Backend"
    PROJECT_PORT: int = 8000
    
    # Firebase
    FIREBASE_CREDENTIALS_PATH: str
    
    # PostgreSQL Database
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int

    COORDINATOR_VALID_EMAIL: str ="@ufrontera.cl"
    STUDENT_STAFF_VALID_EMAIL: str = "@ufromail.cl"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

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