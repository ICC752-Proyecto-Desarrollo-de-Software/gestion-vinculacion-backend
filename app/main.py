from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  # registra todos los modelos ORM en Base.metadata
from app.api.router import api_router
from app.auth.services.auth_service import initialize_firebase
from app.core.config import settings
from app.modules.activities.services.activity_status_scheduler import (
    activity_status_scheduler,
)
from app.shared.calendar.services.calendar_service import get_calendar_service
from app.shared.calendar.services.calendar_watch_scheduler import (
    calendar_watch_scheduler,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Administrador de contexto para la vida útil de la aplicación FastAPI. Inicializa servicios y realiza limpieza al final."""
    initialize_firebase()
    # Iniciar la suscripción automática a Google Calendar si la variable GOOGLE_CALENDAR_WEBHOOK_URL está configurada
    await calendar_watch_scheduler.start(get_calendar_service())
    await activity_status_scheduler.start()
    try:
        yield
    finally:
        # Detener suscripciones activas al apagar el servidor
        await activity_status_scheduler.stop()
        await calendar_watch_scheduler.stop()


app = FastAPI(lifespan=lifespan)

# Configuración de CORS para permitir peticiones desde el frontend en desarrollo
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Endpoint de healthcheck. Devuelve 200 OK si el backend está listo."""
    return {"status": "ok", "service": "backend"}


app.include_router(api_router)


def main() -> None:
    print("Hello from gestion-vinculacion-backend!")


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.PROJECT_PORT, reload=True)
    main()
