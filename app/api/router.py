"""Router raíz de la API (FastAPI)

Agrega los routers de `auth` y de cada módulo bajo el prefijo `/api`.
Cada router define su propio prefijo de dominio y sus tags (por ejemplo, `/auth` → `/api/auth/...`).

- `api_router`: APIRouter raíz que se incluye en `app/main.py`.

Al crear un módulo con endpoints, importar aquí su router con el alias `<nombre>_router` e incluirlo:
primero `auth` y luego los módulos en orden alfabético.
"""

from fastapi import APIRouter

from app.api.dependencies import configure_calendar_reconciler
from app.auth.routers.auth_router import router as auth_router
from app.modules.activities import activities_router, report_router
from app.modules.application_call import application_call_router, invitation_router
from app.modules.certificates import certificates_router
from app.modules.student_staff import (
    academic_router,
    schedule_router,
    student_staff_router,
)
from app.shared.calendar import calendar_router

api_router = APIRouter(prefix="/api")

api_router.include_router(auth_router)
api_router.include_router(academic_router)
api_router.include_router(activities_router)
api_router.include_router(invitation_router)
api_router.include_router(application_call_router)
api_router.include_router(certificates_router)
api_router.include_router(report_router)
api_router.include_router(schedule_router)
api_router.include_router(student_staff_router)
api_router.include_router(calendar_router)

configure_calendar_reconciler()
