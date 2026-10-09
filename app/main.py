from fastapi import FastAPI
from contextlib import asynccontextmanager
from app.auth.services.auth_service import initialize_firebase
from app.auth.routers.auth_router import router as auth_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Administrador de contexto para la vida útil de la aplicación FastAPI. Inicializa servicios y realiza limpieza al final."""
    initialize_firebase()
    yield

app = FastAPI(lifespan=lifespan)

@app.get("/health")
async def health_check():
    """Endpoint de healthcheck. Devuelve 200 OK si el backend está listo."""
    return {"status": "ok", "service": "backend"}

app.include_router(auth_router)

def main():
    print("Hello from gestion-vinculacion-backend!")


if __name__ == "__main__":
    main()
