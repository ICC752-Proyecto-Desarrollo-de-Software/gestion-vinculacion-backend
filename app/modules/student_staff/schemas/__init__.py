"""Esquemas Pydantic del módulo student_staff."""

from app.modules.student_staff.schemas.student_staff_schema import (
    DegreeInfo,
    StaffProfileCreate,
    StaffProfileResponse,
    StaffProfileStatus,
    StaffStatusUpdate,
)

__all__ = [
    "DegreeInfo",
    "StaffProfileCreate",
    "StaffProfileResponse",
    "StaffProfileStatus",
    "StaffStatusUpdate",
]
