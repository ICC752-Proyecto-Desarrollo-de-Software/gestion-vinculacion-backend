"""Módulo de gestión de convocatorias (application_call) e invitaciones a actividades."""

from app.modules.application_call.routers.application_call_router import (
    router as application_call_router,
)

__all__ = ["application_call_router"]
