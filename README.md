# Gestión de Vinculación Backend

Backend para la plataforma de **Gestión de Vinculación Temprana**, desarrollado con **FastAPI**, **PostgreSQL** (SQLAlchemy AsyncIO), **Alembic** y autenticación federada con **Firebase Admin SDK**.

---

## 1. Estructura del Proyecto

El proyecto sigue una estructura modular orientada a dominio y organizada en capas:

```text
gestion-vinculacion-backend/
├── app/
│   ├── main.py              # Inicialización de FastAPI, CORS y lifespan
│   ├── models.py            # Registro centralizado de modelos ORM para Alembic
│   ├── api/
│   │   └── router.py        # Router raíz (/api) donde se montan los módulos
│   ├── core/
│   │   ├── config.py        # Variables de entorno con pydantic-settings
│   │   └── database/        # Motor asíncrono y sesión de base de datos (get_db)
│   ├── auth/                # Módulo transversal de autenticación y autorización
│   │   ├── guards/          # Dependencias de seguridad (auth_guard, etc.)
│   │   ├── routers/         # Endpoints de autenticación (auth_router.py)
│   │   ├── services/        # Lógica de negocio (user_service.py, auth_service.py)
│   │   ├── repositories/    # Consultas SQLAlchemy a la BD (auth_repository.py)
│   │   ├── schemas/         # DTOs y validación con Pydantic (auth_schema.py)
│   │   └── models/          # Entidades ORM (user_model.py, role_model.py, coordinator_model.py)
│   ├── modules/             # Módulos futuros de negocio (ej: /actividades, etc.)
│   └── shared/              # Código y utilitarios compartidos entre módulos
├── migrations/              # Migraciones de base de datos con Alembic
├── scripts/                 # Scripts de utilidad y precarga de datos (seeds)
├── docker-compose.yml       # Orquestación de servicios (db, migrate, api)
├── Dockerfile               # Construcción de la imagen de la API
└── .env.example             # Plantilla de variables de entorno
```

### Regla de Dependencia entre Capas
Para mantener el código ordenado y desacoplado, las dependencias fluyen siempre en una sola dirección:

```text
routers → services → repositories → models
```
- **Routers**: Reciben peticiones HTTP, validan schemas de entrada y llaman a los servicios. No tocan la base de datos directamente.
- **Services**: Contienen la lógica y reglas de negocio. Usan repositorios para persistir o consultar datos.
- **Repositories**: Encapsulan únicamente las consultas a la base de datos (SQLAlchemy). No contienen lógica de negocio.
- **Models**: Definen las tablas y relaciones ORM.

---

## 2. Cómo Correr la API

La forma recomendada de levantar el proyecto en desarrollo es usando **Docker Compose**, que gestiona la base de datos PostgreSQL, ejecuta las migraciones pendientes y arranca el servidor FastAPI.

### Requisitos Previos
- Docker y Docker Compose instalados.
- Archivo de credenciales de Firebase (`firebase-adminsdk.json`) colocado en la raíz del proyecto.

### Pasos:
1. **Configurar el archivo `.env`**:
   ```bash
   cp .env.example .env
   ```
   *(Ajusta las credenciales de PostgreSQL o Firebase en `.env` si es necesario).*

2. **Levantar los contenedores**:
   ```bash
   docker compose up --build
   ```
   Esto iniciará:
   - `db`: Base de datos PostgreSQL en el puerto `5432`.
   - `migrate`: Aplica automáticamente las migraciones con Alembic (`alembic upgrade head`).
   - `api`: Servidor FastAPI en `http://localhost:8000`.

3. **Acceder a la Documentación Interactiva**:
   - **Swagger UI**: [http://localhost:8000/docs](http://localhost:8000/docs)
   - **ReDoc**: [http://localhost:8000/redoc](http://localhost:8000/redoc)
   - **Healthcheck**: [http://localhost:8000/health](http://localhost:8000/health)

---

## 3. Cómo Usar los Seeds (Precarga de Datos)

En la carpeta `scripts/` se incluyen herramientas para poblar la base de datos de forma rápida para pruebas locales.

> [!TIP]
> Ejecuta estos comandos con la base de datos ya levantada (`docker compose up -d db migrate`).

### 3.1. Precargar los Roles Básicos
Inserta en la tabla `roles` los roles requeridos (`coordinador`, `laborante`, `administrador`). Es idempotente (si ya existen, no los duplica):
```bash
docker compose run --rm api python scripts/seed_roles.py
```

### 3.2. Precargar un Coordinador de Prueba
Crea un usuario con rol de coordinador para poder probar el login y el acceso al panel:

- **Con correo por defecto** (`coordinador@ufrontera.cl`):
  ```bash
  docker compose run --rm api python scripts/seed_coordinator.py
  ```

- **Con tu propio correo institucional** (para probar con tu cuenta de Google/Firebase):
  ```bash
  docker compose run --rm api python scripts/seed_coordinator.py tu.correo@ufrontera.cl
  ```
