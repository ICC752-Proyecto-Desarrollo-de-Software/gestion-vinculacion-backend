from fastapi import FastAPI

app = FastAPI()

@app.get("/health")
async def health_check():
    """Endpoint de healthcheck. Devuelve 200 OK si el backend está listo."""
    return {"status": "ok", "service": "backend"}

def main():
    print("Hello from gestion-vinculacion-backend!")


if __name__ == "__main__":
    main()
