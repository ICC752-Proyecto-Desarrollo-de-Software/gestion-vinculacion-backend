"""Esquemas Pydantic del módulo student_staff."""

from app.modules.student_staff.schemas.academic_schema import (
    DegreeResponse,
    FacultyResponse,
)
from app.modules.student_staff.schemas.student_staff_schema import (
    DegreeInfo,
    StaffProfileCreate,
    StaffProfileResponse,
    StaffProfileStatus,
    StaffStatusUpdate,
)

__all__ = [
    "DegreeInfo",
    "DegreeResponse",
    "FacultyResponse",
    "StaffProfileCreate",
    "StaffProfileResponse",
    "StaffProfileStatus",
    "StaffStatusUpdate",
]
