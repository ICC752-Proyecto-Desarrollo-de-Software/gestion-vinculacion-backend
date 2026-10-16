"""Módulo de configuración de la base de datos (SQLAlchemy)

Centraliza la configuración de la base de datos y proporciona un generador de sesión para inyección de dependencias en FastAPI.

- `engine`: Motor de base de datos asíncrono creado a partir de la URL de conexión.
- `SessionLocal`: Fábrica de sesiones asíncronas para la base de datos
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

engine = create_async_engine(settings.database_url)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Generador de sesión de base de datos para inyección de dependencias en FastAPI."""
    async with SessionLocal() as session:
        yield session