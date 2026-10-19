from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  # registra todos los modelos ORM en Base.metadata
from app.api.router import api_router
from app.auth.services.auth_service import initialize_firebase
from app.core.config import settings
from app.shared.calendar import calendar_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Administrador de contexto para la vida útil de la aplicación FastAPI. Inicializa servicios y realiza limpieza al final."""
    initialize_firebase()
    yield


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
async def health_check():
    """Endpoint de healthcheck. Devuelve 200 OK si el backend está listo."""
    return {"status": "ok", "service": "backend"}


app.include_router(api_router)
app.include_router(calendar_router)


def main():
    print("Hello from gestion-vinculacion-backend!")


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.PROJECT_PORT, reload=True)
    main()
