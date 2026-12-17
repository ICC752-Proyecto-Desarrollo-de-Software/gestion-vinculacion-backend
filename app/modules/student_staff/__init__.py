"""Módulo de gestión de laborantes (student_staff)."""

from app.modules.student_staff.routers.academic_router import (
    router as academic_router,
)
from app.modules.student_staff.routers.schedule_router import (
    router as schedule_router,
)
from app.modules.student_staff.routers.student_staff_router import (
    router as student_staff_router,
)

__all__ = ["academic_router", "schedule_router", "student_staff_router"]
