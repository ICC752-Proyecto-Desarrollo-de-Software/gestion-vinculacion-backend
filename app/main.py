from fastapi import FastAPI
from contextlib import asynccontextmanager
from app.auth.services.firebase_service import initialize_firebase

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

def main():
    print("Hello from gestion-vinculacion-backend!")


if __name__ == "__main__":
    main()
