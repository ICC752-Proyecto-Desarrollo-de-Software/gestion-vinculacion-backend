"""Pruebas de validación y compatibilidad de esquemas Pydantic de asistencia.

Valida la serialización, consistencia de alias, valores por defecto
y validaciones estructurales (como min_length en lotes).
"""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.modules.activities.schemas.attendance_schema import (
    ActivityAttendanceBatchUpdateRequest,
    ActivityAttendanceBatchUpdateResponse,
    ActivityAttendanceListResponse,
    AttendanceItemUpdate,
    AttendanceRecordResponse,
    AttendanceUpdateItemSchema,
)


def test_attendance_item_update_defaults_and_alias() -> None:
    """Verifica instanciación de AttendanceItemUpdate y su alias de compatibilidad."""
    item = AttendanceItemUpdate(id_staff=5)
    assert item.id_staff == 5
    assert item.attended is None

    item_with_status = AttendanceUpdateItemSchema(id_staff=10, attended=True)
    assert item_with_status.id_staff == 10
    assert item_with_status.attended is True


def test_activity_attendance_batch_update_request_validation() -> None:
    """Verifica que el lote requiera al menos un elemento (min_length=1)."""
    # Lote válido con 1 elemento
    req = ActivityAttendanceBatchUpdateRequest(
        items=[AttendanceItemUpdate(id_staff=1, attended=True)]
    )
    assert len(req.items) == 1

    # Lote inválido: lista vacía debe disparar ValidationError
    with pytest.raises(ValidationError) as exc_info:
        ActivityAttendanceBatchUpdateRequest(items=[])
    errors = exc_info.value.errors()
    assert any(err["type"] == "too_short" for err in errors)


def test_attendance_record_response_hours_synchronization() -> None:
    """Verifica la sincronización bidireccional entre hours_worked y worked_hours."""
    now = datetime.now(UTC)

    # Caso 1: provisto hours_worked, worked_hours es None
    rec1 = AttendanceRecordResponse(
        id_staff=1,
        staff_name="Juan Pérez",
        staff_email="j.perez@ufro.cl",
        hours_worked=4.5,
        attendance_at=now,
    )
    assert rec1.hours_worked == 4.5
    assert rec1.worked_hours == 4.5

    # Caso 2: provisto worked_hours con hours_worked por defecto 0.0
    rec2 = AttendanceRecordResponse(
        id_staff=2,
        staff_name="Carla Soto",
        staff_email="c.soto@ufro.cl",
        worked_hours=3.0,
    )
    assert rec2.hours_worked == 3.0
    assert rec2.worked_hours == 3.0


def test_activity_attendance_list_response_backward_compatibility() -> None:
    """Verifica que los alias .attendances e .items funcionen idénticos a .staff."""
    rec = AttendanceRecordResponse(
        id_staff=1,
        staff_name="Juan Pérez",
        staff_email="j.perez@ufro.cl",
        hours_worked=2.0,
    )
    list_resp = ActivityAttendanceListResponse(
        id_activity="act-list-1",
        total_assigned=1,
        total_attended=1,
        activity_duration_hours=2.0,
        staff=[rec],
    )

    assert list_resp.staff[0].id_staff == 1
    assert list_resp.attendances[0].id_staff == 1
    assert list_resp.items[0].id_staff == 1


def test_activity_attendance_batch_update_response_backward_compatibility() -> None:
    """Verifica que el alias .staff retorne el contenido de .items en la respuesta de lote."""
    rec = AttendanceRecordResponse(
        id_staff=1,
        staff_name="Juan Pérez",
        staff_email="j.perez@ufro.cl",
        hours_worked=2.0,
    )
    batch_resp = ActivityAttendanceBatchUpdateResponse(
        updated_count=1,
        items=[rec],
        id_activity="act-batch-1",
    )

    assert batch_resp.items[0].id_staff == 1
    assert batch_resp.staff[0].id_staff == 1
    assert batch_resp.updated_count == 1
