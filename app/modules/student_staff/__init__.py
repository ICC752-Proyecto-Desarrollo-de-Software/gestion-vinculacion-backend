"""Módulo de gestión de laborantes (student_staff)."""

from app.modules.student_staff.routers.student_staff_router import (
    router as student_staff_router,
)

__all__ = ["student_staff_router"]
