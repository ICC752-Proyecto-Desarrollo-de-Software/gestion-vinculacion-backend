---
title: Arquitectura General del Backend
owner: "Equipo de Desarrollo de Software - Vinculación Temprana UFRO"
status: active
last_reviewed: "2026-11-23"
---

# Arquitectura General del Backend

Este documento describe la estructura fundamental, las fronteras de dominio y los principios de diseño que rigen el backend de la plataforma de **Gestión de Vinculación Temprana**. Sigue el marco metodológico **Diataxis** en su cuadrante de **Explicación** (*Explanation*), facilitando la comprensión técnica e integral de la solución.

---

## 1. Propósito y Misión del Sistema

El backend centraliza y automatiza los procesos operativos de vinculación temprana en la Universidad de La Frontera:
- Coordinación y programación de actividades de difusión académica y vocacional.
- Gestión del ciclo de vida de convocatorias y selección transaccional de estudiantes laborantes (**staff**).
- Verificación de asistencias y generación de reportes consolidados para liquidación de pagos.
- Sincronización bidireccional con el calendario institucional y notificación directa de eventos.

---

## 2. Diagrama de Contexto del Backend (C4 Nivel 1)

El siguiente diagrama delimita las fronteras inmediatas del backend, sus actores y dependencias externas.

> Para los diagramas C4 formales a nivel de solución global del proyecto (Contexto Nivel 1 y Contenedores Nivel 2 de la plataforma completa), la fuente autoritativa del sistema reside en el repositorio de documentación central `gestion-vinculacion-docs/project/arquitectura/c4/`.

```mermaid
flowchart TD
    subgraph Actores ["Actores Humanos"]
        Coord["Coordinador de Vinculación<br/>(@ufrontera.cl)"]
        Staff["Estudiante Laborante / Staff<br/>(@ufromail.cl)"]
        Admin["Administrador del Sistema"]
    end

    subgraph Plataforma ["Gestión de Vinculación"]
        Frontend["Frontend Web SPA<br/>(Next.js)"]
        Backend["API Backend<br/>(FastAPI / Python 3.14)"]
    end

    subgraph Externos ["Sistemas Externos"]
        Firebase["Firebase Authentication<br/>(OAuth2 / Google)"]
        GCalendar["Google Calendar API<br/>(Service Account)"]
        SMTP["Servidor SMTP UFRO<br/>(aiosmtplib / TLS)"]
        Postgres[("Base de Datos<br/>PostgreSQL 16")]
    end

    Coord -->|"Interactúa con actividades y convocatorias"| Frontend
    Staff -->|"Postula y consulta horarios"| Frontend
    Admin -->|"Administra configuración y roles"| Frontend

    Frontend -->|"Peticiones HTTP REST con Bearer Token"| Backend

    Backend -->|"Valida tokens JWT federados"| Firebase
    Backend -->|"Sincroniza eventos y registra webhooks"| GCalendar
    Backend -->|"Emite correos con .ics y enlaces"| SMTP
    Backend -->|"Persiste datos relacionales (Asyncpg)"| Postgres
```

---

## 3. Diagrama de Componentes del Backend (C4 Nivel 3)

El diseño interno del backend es **modular orientado a dominios** y organizado en **capas de componentes unidireccionales**:

```mermaid
flowchart LR
    subgraph Routers ["Capa Routers (app/api/router.py)"]
        R_Auth["/api/auth"]
        R_Act["/api/activities"]
        R_App["/api/application-calls<br/>/api/invitations"]
        R_Staff["/api/student-staff"]
        R_Cal["/api/calendar"]
    end

    subgraph Services ["Capa de Servicios de Negocio"]
        S_Auth["AuthService / UserService"]
        S_Act["ActivityService / AttendanceService / ReportService"]
        S_App["ApplicationCallService / InvitationService"]
        S_Staff["StudentStaffService / AvailabilityService"]
        S_Cal["CalendarService / CalendarSyncService"]
        S_Notif["NotificationService / TemplateRenderer"]
        S_ICal["ICalendarService (RFC 5545)"]
    end

    subgraph Repositories ["Capa de Repositorios (SQLAlchemy)"]
        Repo_Auth["AuthRepository"]
        Repo_Act["ActivityRepository / AttendanceRepository"]
        Repo_App["ApplicationCallRepository"]
        Repo_Staff["StudentStaffRepository / ScheduleRepository"]
    end

    subgraph Persistence ["Persistencia Relacional"]
        DB[("PostgreSQL 16<br/>(asyncpg)")]
    end

    R_Auth --> S_Auth
    R_Act --> S_Act
    R_App --> S_App
    R_Staff --> S_Staff
    R_Cal --> S_Cal

    S_App -.->|"Notifica asignación"| S_Notif
    S_App -.->|"Lee eventos"| S_Cal
    S_Act -.->|"Reconcilia cambios"| S_Cal
    S_Notif -->|"Genera invitaciones iCal"| S_ICal

    S_Auth --> Repo_Auth
    S_Act --> Repo_Act
    S_App --> Repo_App
    S_Staff --> Repo_Staff

    Repo_Auth --> DB
    Repo_Act --> DB
    Repo_App --> DB
    Repo_Staff --> DB
```

---

## 4. Principios y Reglas de Arquitectura

### 4.1 Dirección Unidireccional de Dependencias
```text
routers → services → repositories → models
```
- **Routers (`_router.py`):** Frontera HTTP. Declaran dependencias FastAPI (`Depends`), reciben y validan DTOs Pydantic (`_schema.py`), gestionan códigos de estado HTTP y delegan la ejecución a los servicios. Tienen prohibido acceder a la sesión de base de datos directamente o formular queries.
- **Services (`_service.py`):** Corazón del dominio. Implementan validaciones de negocio, orquestan transacciones (`session.commit()` / `session.rollback()`), consumen repositorios y despachan tareas secundarias. La gestión de transacciones es explícita (la dependencia `get_db` no realiza commit automático).
- **Repositories (`_repository.py`):** Encapsulación de persistencia. Contienen únicamente sentencias de lectura y escritura SQLAlchemy (`select`, `insert`, `update`, `delete`). Tienen prohibido albergar reglas o bifurcaciones de negocio.
- **Models (`_model.py`):** Declaración de entidades relacionales derivadas del `Base` declarativo común.

### 4.2 Aislamiento Estricto del Módulo de Autenticación
`app/auth/` es un módulo transversal de seguridad. **Queda terminantemente prohibido que `app/auth/` dependa o importe módulos de negocio (`app/modules/*`)**. Cualquier interacción de negocio que involucre usuarios se orquesta desde los servicios de los módulos de negocio hacia los repositorios de auth, nunca en sentido inverso.

---

## 5. Subsistemas Clave de Dominio

### 5.1 Autenticación Federada y Resolución de Roles
1. **Validación Federada:** El cliente web se autentica mediante Google en Firebase Auth y envía el Bearer Token en la cabecera `Authorization`.
2. **Extracción y Validación (`auth_guard.py`):** El backend valida la firma criptográfica con `firebase-admin` y extrae el correo electrónico institucional. El UID interno de Firebase **no se persiste** en la base de datos relacional.
3. **Resolución de Usuario Local:**
   - Si el dominio del correo coincide con `COORDINATOR_VALID_EMAIL` (`@ufrontera.cl`), el usuario debe estar previamente registrado en la tabla `coordinators`; en caso contrario se deniega con HTTP 403.
   - Si el dominio coincide con `STUDENT_STAFF_VALID_EMAIL` (`@ufromail.cl`), el usuario se aprovisiona automáticamente en `users` en su primer inicio de sesión con rol `laborante`.
4. **Guards de Seguridad:**
   - `auth_guard`: Requiere cualquier usuario autenticado válido.
   - `coordinator_guard`: Exige rol `coordinador` o `administrador`.
   - `student_staff_guard`: Exige rol `laborante`.

### 5.2 Google Calendar e Invitaciones a Staff sin DWD
1. **Integración con Google Calendar API:** El backend interactúa con el Google Calendar central del coordinador mediante una `Service Account` de Google Cloud.
2. **Problema de Domain-Wide Delegation (DWD):** La cuenta de servicio carece de permisos de delegación en todo el dominio institucional de la universidad (`admin.google.com`). Intentar insertar a los laborantes directamente como `attendees` desde la Service Account es rechazado por la API de Google.
3. **Mecanismo Desacoplado de Invitación:**
   - **Motor iCalendar RFC 5545 (`ICalendarService`):** Cuando un staff es asignado a una actividad (vía convocatoria, selección o invitación directa), se genera un archivo `.ics` estándar con `METHOD:REQUEST`, `STATUS:CONFIRMED` y `UID:{activity_id}@vinculacion.ufrontera.cl`.
   - **MIME Multipart Inline:** `NotificationService` adjunta el buffer `.ics` con cabecera `Content-Type: text/calendar; method=REQUEST`. Al recibirse en la casilla `@ufromail.cl`, Gmail reconoce interactivamente el evento y permite agregarlo al calendario personal del estudiante en 1 clic.
   - **Deep-Link de Respaldo:** En la plantilla de correo se incorpora un botón con URL de plantilla web (`https://calendar.google.com/calendar/render?action=TEMPLATE&...`) para clientes que no procesen adjuntos iCalendar.
   - **Privacidad Preservada:** El calendario global del coordinador nunca se expone ni se comparte masivamente con los estudiantes.

### 5.3 Ciclo de Vida de Convocatorias y Asignaciones
1. **Apertura:** El coordinador crea una convocatoria vinculada a una actividad programada, restringiendo opcionalmente las carreras destinatarias (`application_call_degrees`). Se emite correo a los laborantes habilitados.
2. **Postulación:** Los laborantes registran su interés (`call_applications`). Se audita la hora exacta de recepción para respetar el orden de llegada.
3. **Confirmación Transaccional:** El coordinador confirma la selección de postulantes en una única transacción:
   - Los seleccionados pasan a estado `seleccionada` y se insertan en `activity_staff`.
   - Las postulaciones no seleccionadas pasan a estado `en_espera`.
   - La convocatoria pasa a estado `cerrada`.
   - Si ocurre un conflicto de unicidad previo, se realiza `rollback` completo para preservar la consistencia.
4. **Despacho de Notificaciones:** Se encola el envío asíncrono de correos con el adjunto iCal y botón web para cada seleccionado.

### 5.4 Ciclo de Vida de la Aplicación (Lifespan de FastAPI)
Al iniciar el servidor en `app/main.py`:
- Se inicializa el motor de base de datos y se verifica conectividad.
- Se arranca el programador en segundo plano `calendar_watch_scheduler`, encargado de renovar periódicamente el canal de notificación push (webhook) con Google Calendar antes de su expiración.
- Al apagar el servidor, se detienen limpiamente los schedulers y se cierran las conexiones del pool de SQLAlchemy.

---

## 6. Protocolo de Extensibilidad (Registro de Nuevos Módulos)

Para incorporar un nuevo módulo de negocio respetando la arquitectura:

1. **Estructura Interna del Módulo (`app/modules/<nombre>/`):**
   ```text
   app/modules/<nombre>/
   ├── models/            # Entidades ORM (<entidad>_model.py)
   ├── repositories/      # Consultas SQL (<entidad>_repository.py)
   ├── schemas/           # Esquemas Pydantic (<entidad>_schema.py)
   ├── services/          # Lógica de negocio (<entidad>_service.py)
   ├── routers/           # Endpoints HTTP (<entidad>_router.py)
   └── __init__.py        # Re-exporta el router principal
   ```
2. **Registro de Modelos en `app/models.py`:**
   Importar el **paquete** `models` del nuevo módulo (nunca archivos individuales) con `# noqa: F401`. Mantener el orden: primero `app.auth.models`, luego los módulos de negocio en orden alfabético. Esto garantiza que Alembic detecte los metadatos para autogenerar migraciones.
3. **Montaje del Router en `app/api/router.py`:**
   Importar el router como `<nombre>_router` e invocar `api_router.include_router(<nombre>_router)`.
4. **Versionamiento de Base de Datos:**
   Generar y aplicar la migración:
   ```bash
   uv run alembic revision --autogenerate -m "crear_tablas_<nombre>"
   uv run alembic upgrade head
   ```
5. **Aislamiento de Pruebas:**
   Escribir las pruebas en `tests/modules/<nombre>/` y verificar aislamiento de importaciones ejecutando `uv run pytest tests/test_import_isolation.py`.
