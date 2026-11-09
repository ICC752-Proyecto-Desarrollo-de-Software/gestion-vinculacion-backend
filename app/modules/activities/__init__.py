"""Módulo de gestión de actividades (activities)."""

from app.modules.activities.routers.activity_router import router as activities_router
from app.modules.activities.routers.payment_report_router import (
    router as payment_report_router,
)

__all__ = ["activities_router", "payment_report_router"]
