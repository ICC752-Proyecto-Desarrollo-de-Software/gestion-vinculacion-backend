# Scripts de Verificación y Mantenimiento

Esta carpeta contiene utilitarios y scripts de ejecución manual para el entorno de desarrollo local. **No forman parte del código que corre en producción**, sino que sirven como herramientas de diagnóstico y comprobación de integraciones.

---

## 1. Script: `test_calendar_live.py`

### ¿Qué hace este script?
Es una herramienta de prueba interactiva de extremo a extremo que se comunica directamente con la **Google Calendar API v3** usando las credenciales del proyecto configuradas en `.env`.

1. **Valida Credenciales:** Comprueba que el archivo JSON de Firebase / Google Cloud (`FIREBASE_CREDENTIALS_PATH`) sea válido y que el cliente de Google Calendar se inicialice correctamente.
2. **Prueba de Lectura:** Consulta y lista los eventos agendados en el calendario institucional definido en `GOOGLE_CALENDAR_ID`.
3. **Prueba de Escritura:** Crea un evento de prueba en vivo titulado `[PRUEBA] Actividad de Vinculación Temprana` para dentro de 2 días en el campus de la UFRO y retorna el enlace web de Google Calendar.

### Requisitos previos
* Tener el archivo `.env` configurado con:
  ```dotenv
  FIREBASE_CREDENTIALS_PATH=./develop-vct-firebase-adminsdk-fbsvc-4a6a7fbee4.json
  GOOGLE_CALENDAR_ID=3d01f1d95dd0bae858538b05a986b4e969ef95a5a87c397e906d6e15226396a4@group.calendar.google.com
  ```
* Haber ejecutado `py -m uv sync` para contar con las dependencias de Google Calendar.

### Ejecución
Desde la raíz del proyecto, ejecutar:

```powershell
py -m uv run python scripts/test_calendar_live.py
```

---

## 2. ¿Cómo funciona el sistema en producción (sin este script)?

En el funcionamiento real de la aplicación, **este script no se ejecuta**. Todo el ciclo de vida de los eventos es gestionado por la API REST de FastAPI y consumido por el Frontend:

```text
┌─────────────────┐       Petición HTTP REST       ┌────────────────────────┐       Google Calendar API       ┌───────────────────────┐
│                 │ ─────────────────────────────▶ │                        │ ──────────────────────────────▶ │                       │
│    FRONTEND     │     POST /activities           │   MÓDULO ACTIVITIES    │   Service Account en segundo    │    GOOGLE CALENDAR    │
│  (React / Vue)  │ ◀───────────────────────────── │ (app/shared/calendar)  │ ◀────────────────────────────── │      (Nube UFRO)      │
└─────────────────┘        Respuesta JSON          └────────────────────────┘          plano                  └───────────────────────┘
```

### Arquitectura en producción:
1. **Desacoplamiento total del Frontend:**
   * El Frontend nunca se comunica con Google ni maneja claves privadas. Solo interactúa con los endpoints del negocio (por ejemplo `POST /activities`).
2. **Servicio Compartido (`app/shared/calendar/`):**
   * El cliente de Google Calendar vive en [app/shared/calendar/services/calendar_service.py](../app/shared/calendar/services/calendar_service.py) estructurado en sus capas (`services/`, `schemas/`), accesible como singleton por cualquier módulo.
   * Cuenta con un fallback automático: si la Service Account no cuenta con *Domain-Wide Delegation*, registra a los participantes dentro de la descripción del evento sin fallar.
3. **Integración con la Base de Datos (Célula 1):**
   * Cuando Célula 1 finalice el módulo de Actividades en PostgreSQL, el servicio de actividades (`app/modules/activities/services/activity_service.py`) simplemente inyectará `get_calendar_service()` para crear el evento y guardar el `google_calendar_event_id` en la tabla relacional.

---

## 3. Pasos para que Cris pruebe este módulo

Si eres Cris y vas a probar este avance en tu máquina:

1. **Obtener el código:**
   ```powershell
   git fetch
   git checkout feature/google-calendar-integration
   git pull
   ```
2. **Sincronizar dependencias:**
   ```powershell
   py -m uv sync
   ```
3. **Configurar tu `.env`:**
   Asegúrate de que tu `.env` contenga:
   ```dotenv
   GOOGLE_CALENDAR_ID=3d01f1d95dd0bae858538b05a986b4e969ef95a5a87c397e906d6e15226396a4@group.calendar.google.com
   ```
4. **Aceptar la invitación de Google Calendar:**
   Revisa tu bandeja de entrada en tu correo institucional (`@ufromail.cl`). Abre la invitación de Google Calendar y presiona **"Añadir este calendario"** (o usa el enlace directo que te comparta Gustavo).
5. **Ejecutar las pruebas:**
   * **Diagnóstico en vivo:**
     ```powershell
     py -m uv run python scripts/test_calendar_live.py
     ```
   * **Tests unitarios automatizados:**
     ```powershell
     py -m uv run pytest tests -v
     ```

--------------------------------------------------------------------------------

#### 4. Script: seed_laborante.py
##### ¿Qué hace este script?
Puebla la base de datos PostgreSQL local con los registros necesarios para un laborante de prueba (Rol `laborante`, Usuario, Facultad, Carrera y registro relacional en `student_staff`). Además, se conecta a tu proyecto de Firebase Auth para crear el usuario, generar un *Custom Token* y canjearlo automáticamente por un **ID Token REAL** de Firebase, listo para autenticar peticiones en Swagger UI (`http://localhost:8000/docs`).

##### Requisitos previos
* Tener la base de datos levantada y los roles precargados (`docker compose run --rm api python scripts/seed_roles.py`).
* Tener tu archivo `firebase-adminsdk.json` colocado en la raíz del proyecto.
* Contar con la **Web API Key** de tu proyecto personal en Firebase Console.

##### Ejecución
Desde la raíz del proyecto, ejecutar (reemplazando `TU_WEB_API_KEY` por tu clave):
```bash
docker compose run --rm -e FIREBASE_WEB_API_KEY="TU_WEB_API_KEY" -v "$(pwd)/firebase-adminsdk.json:/app/firebase-adminsdk.json" api python -m scripts.seed_laborante
```