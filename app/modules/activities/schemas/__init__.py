"""Paquete de esquemas Pydantic del módulo activities."""

from app.modules.activities.schemas.activity_schema import (
    ActivityCreate,
    ActivityListResponse,
    ActivityResponse,
    ActivityUpdate,
)
from app.modules.activities.schemas.attendance_schema import (
    ActivityAttendanceBatchUpdateRequest,
    ActivityAttendanceBatchUpdateResponse,
    ActivityAttendanceListResponse,
    ActivityAttendanceResponse,
    AttendanceItemUpdate,
    AttendanceRecordResponse,
    AttendanceUpdateItemSchema,
    StaffAttendanceItemResponse,
)

__all__ = [
    "ActivityAttendanceBatchUpdateRequest",
    "ActivityAttendanceBatchUpdateResponse",
    "ActivityAttendanceListResponse",
    "ActivityAttendanceResponse",
    "ActivityCreate",
    "ActivityListResponse",
    "ActivityResponse",
    "ActivityUpdate",
    "AttendanceItemUpdate",
    "AttendanceRecordResponse",
    "AttendanceUpdateItemSchema",
    "StaffAttendanceItemResponse",
]
