# Gestión de Vinculación Backend

Backend para la plataforma de **Gestión de Vinculación Temprana** (Universidad de La Frontera - UFRO), desarrollado con **FastAPI**, **PostgreSQL** (SQLAlchemy AsyncIO), **Alembic** y autenticación federada con **Firebase Admin SDK**.

Para detalles profundos sobre el diseño del sistema, diagramas C4 y subsistemas de integración, consulta [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Tabla de Contenidos

- [Características Principales](#características-principales)
- [Arquitectura y Stack Tecnológico](#arquitectura-y-stack-tecnológico)
- [Mapa de Módulos del Sistema](#mapa-de-módulos-del-sistema)
- [Requisitos Previos](#requisitos-previos)
- [Inicio Rápido (Quick Start en 2 Minutos)](#inicio-rápido-quick-start-en-2-minutos)
- [Comandos de Desarrollo y Verificación](#comandos-de-desarrollo-y-verificación)
- [Precarga de Datos (Seeds)](#precarga-de-datos-seeds)
- [Variables de Entorno Esenciales](#variables-de-entorno-esenciales)
- [Documentación Interactiva](#documentación-interactiva)

---

## Características Principales

- **Gestión Integral de Actividades:** Creación, reprogramación, cálculo de estados efectivos, registro de asistencias y exportación de liquidaciones de pago en Excel.
- **Convocatorias y Asignaciones de Staff:** Flujo completo de apertura de convocatorias, postulación por orden de llegada, selección transaccional e invitaciones directas a laborantes.
- **Sincronización con Google Calendar:** Integración con la API de Google Calendar mediante cuenta de servicio con sincronización saliente desde el backend, webhook push receptor unidireccional (reconciliación Google Calendar -> PostgreSQL) y despacho de invitaciones estándar iCalendar (RFC 5545 / `.ics`) a las casillas institucionales de los laborantes sin requerir Domain-Wide Delegation (DWD).
- **Notificaciones Transaccionales:** Emisión asíncrona de correos con plantillas HTML/texto (Jinja2) y reintentos ante fallos SMTP transitorios vía `aiosmtplib`.
- **Autenticación Federada:** Verificación de tokens JWT mediante Firebase Admin SDK y resolución automática de roles en base de datos local según dominio institucional (`@ufrontera.cl` para coordinadores, `@ufromail.cl` para laborantes).

---

## Arquitectura y Stack Tecnológico

- **Lenguaje / Runtime:** Python `>=3.14` gestionado con `uv`.
- **Framework Web:** FastAPI `>=0.142.2` (ASGI asíncrono).
- **Persistencia y ORM:** PostgreSQL con `asyncpg` y SQLAlchemy `>=2.1.4` (AsyncIO).
- **Control de Esquemas:** Alembic (migraciones versionadas en `migrations/`).
- **Autenticación:** Firebase Admin SDK (`firebase-admin`).
- **Integraciones:** Google API Python Client, Jinja2, openpyxl, aiosmtplib.

### Regla de Dependencia Unidireccional
```text
routers → services → repositories → models
```
- **Routers:** Reciben peticiones HTTP, validan esquemas Pydantic y delegan en los servicios. No interactúan directamente con la base de datos.
- **Services:** Concentran las reglas de negocio y orquestación. Pueden comunicarse con otros servicios o utilitarios compartidos.
- **Repositories:** Encapsulan exclusivamente las operaciones de lectura/escritura en base de datos con SQLAlchemy. No alojan reglas de negocio.
- **Models:** Definen las entidades y tablas relacionales de la base de datos.

> **Importante:** El módulo transversal `app/auth/` no debe depender de ningún módulo de negocio (`app/modules/*`).

---

## Mapa de Módulos del Sistema

| Módulo / Paquete | Capas y Rutas | Responsabilidad Principal |
| :--- | :--- | :--- |
| **`app/auth/`** | `/api/auth/` | Autenticación, resolución de usuario por correo único, guards (`coordinator_guard`, `student_staff_guard`) y roles. |
| **`app/modules/activities/`** | `/api/activities/`, `/api/reports/` | CRUD de actividades, registro de asistencia, reportes de pago, KPIs y exportación a planilla Excel. |
| **`app/modules/application_call/`** | `/api/application-call/`, `/api/application-call/invitations/` | Gestión de convocatorias, postulaciones, asignación directa y respuesta a invitaciones directas. |
| **`app/modules/student_staff/`** | `/api/student-staff/`, `/api/academic/` | Perfil de laborantes, catálogo académico (facultades, carreras) y gestión de disponibilidad horaria. |
| **`app/shared/calendar/`** | `/api/calendar/` | Sincronización con Google Calendar, webhook push de eventos, scheduler de renovación y motor iCalendar RFC 5545 (`ICalendarService`). |
| **`app/shared/notifications/`** | Interno | Renderizado de plantillas Jinja2, composición MIME multipart con adjunto `.ics` y envío SMTP en segundo plano (`NotificationService`). |
| **`app/shared/document_generation/`** | Interno | Generación programática de planillas Excel (.xlsx) con `openpyxl`. |

---

## Requisitos Previos

- Docker `>= 24.0` y Docker Compose `v2` *(recomendado)*.
- Opcional para desarrollo nativo: `uv` instalado (`curl -LsSf https://astral.sh/uv/install.sh | sh`) y Python `>=3.14`.
- Archivo de credenciales de Firebase (`firebase-adminsdk.json`) en la raíz del proyecto.

---

## Inicio Rápido (Quick Start en 2 Minutos)

### Opción A: Con Docker Compose (Recomendado)

```bash
# 1. Copiar plantilla de entorno
cp .env.example .env

# 2. Levantar los servicios (DB, migraciones automáticas y API)
docker compose up --build
```

El servidor API quedará disponible en `http://localhost:8000`.

### Opción B: Entorno Nativo con `uv`

```bash
# 1. Configurar variables de entorno (apuntando a una BD Postgres accesible)
cp .env.example .env

# 2. Instalar dependencias del proyecto
uv sync

# 3. Aplicar migraciones
uv run alembic upgrade head

# 4. Iniciar el servidor de desarrollo
uv run uvicorn app.main:app --reload
```

---

## Comandos de Desarrollo y Verificación

```bash
# Ejecutar la suite completa de pruebas unitarias e integración
uv run pytest

# Ejecutar una prueba específica
uv run pytest tests/shared/calendar/test_ical_service.py -v

# Verificación de linter estático (CI)
uv run --only-group dev ruff check .

# Formateo de código según los estándares del proyecto
uv run --only-group dev ruff format .

# Generar una nueva migración con detección automática
uv run alembic revision --autogenerate -m "descripcion_del_cambio"

# Aplicar migraciones hasta la versión más reciente
uv run alembic upgrade head
```

---

## Precarga de Datos (Seeds)

Herramientas para poblar la base de datos de desarrollo con datos iniciales:

```bash
# 1. Insertar roles básicos (coordinador, laborante, administrador) - Idempotente
docker compose run --rm api python scripts/seed_roles.py

# 2. Precargar un coordinador de pruebas con correo institucional
docker compose run --rm api python scripts/seed_coordinator.py coordinador@ufrontera.cl

# 3. Precargar catálogo de facultades y carreras
docker compose run --rm api python scripts/seed_faculties_degrees.py
```

---

## Variables de Entorno Esenciales

| Variable | Requerida | Valor por Defecto | Descripción |
| :--- | :---: | :--- | :--- |
| `POSTGRES_USER` | No | `postgres` | Usuario de conexión a PostgreSQL (requerido en `.env` para Docker Compose). |
| `POSTGRES_PASSWORD` | No | `postgres` | Contraseña del usuario de PostgreSQL (requerida en `.env` para Docker Compose). |
| `POSTGRES_DB` | No | `gestion_vinculacion_db` | Nombre de la base de datos PostgreSQL (requerido en `.env` para Docker Compose). |
| `POSTGRES_HOST` | No | `localhost` | Host del servidor PostgreSQL (`db` dentro de Docker Compose). |
| `POSTGRES_PORT` | No | `5432` | Puerto de conexión a PostgreSQL. |
| `FIREBASE_CREDENTIALS_PATH` | Sí | `./firebase-adminsdk.json` | Ruta local del archivo de credenciales de Firebase. |
| `COORDINATOR_VALID_EMAIL` | No | `@ufrontera.cl` | Dominio institucional requerido para el rol de coordinador. |
| `STUDENT_STAFF_VALID_EMAIL` | No | `@ufromail.cl` | Dominio institucional requerido para el rol de laborante. |
| `GOOGLE_CALENDAR_ID` | No | `primary` | Identificador del Google Calendar gestionado por la Service Account. |
| `SMTP_HOST` / `SMTP_PORT` | No | `smtp.gmail.com:587` | Parámetros del servidor SMTP para notificaciones por correo. |
| `FRONTEND_URL` | No | `http://localhost:3000` | URL base del cliente web (empleada para enlaces en correos). |

---

## Documentación Interactiva

Con la API en ejecución, puedes explorar los contratos REST en:

- **Swagger UI:** [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc:** [http://localhost:8000/redoc](http://localhost:8000/redoc)
- **Healthcheck:** [http://localhost:8000/health](http://localhost:8000/health)
