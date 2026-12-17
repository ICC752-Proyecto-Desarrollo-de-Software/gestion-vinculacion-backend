"""Módulo de gestión de actividades (activities)."""

from app.modules.activities.routers.activity_router import router as activities_router
from app.modules.activities.routers.report_router import (
    router as report_router,
)

# Alias para compatibilidad con código existente
payment_report_router = report_router

__all__ = ["activities_router", "payment_report_router", "report_router"]
