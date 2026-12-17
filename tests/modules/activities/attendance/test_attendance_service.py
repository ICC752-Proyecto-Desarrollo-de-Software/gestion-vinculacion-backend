"""Pruebas unitarias para la lógica de negocio en AttendanceService.

Valida el cálculo de duración y horas trabajadas, las validaciones de ciclo de vida
y pertenencia de lote, y el control transaccional explícito (commit y rollback).
"""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app.auth.models.user_model import User
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.schemas.attendance_schema import (
    ActivityAttendanceBatchUpdateRequest,
    AttendanceItemUpdate,
)
from app.modules.activities.services.attendance_service import AttendanceService
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)


def create_sample_activity(
    activity_id: str = "act-test-100",
    status: ActivityStatus = ActivityStatus.SCHEDULED,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Activity:
    """Construye una instancia de prueba para Activity."""
    if start is None:
        start = datetime(2026, 11, 10, 10, 0, tzinfo=UTC)
    if end is None:
        end = datetime(2026, 11, 10, 13, 30, tzinfo=UTC)

    return Activity(
        id_activity=activity_id,
        activity_start_datetime=start,
        activity_end_datetime=end,
        activity_type=ActivityType.TALK,
        activity_status=status,
        activity_hourly_payment=30000,
        activity_id_coordinator=1,
    )


def create_sample_activity_staff(
    id_staff: int,
    id_activity: str = "act-test-100",
    attended: bool | None = None,
    name: str = "Laborante",
    lastname: str = "Prueba",
    email: str = "laborante@ufromail.cl",
    rut: str = "12345678-9",
) -> ActivityStaff:
    """Construye una instancia de prueba para ActivityStaff con relaciones asociadas."""
    user = User(
        id_user=id_staff,
        user_name=name,
        user_lastname=lastname,
        user_email=email,
        user_id_role=3,
    )
    student_staff = StudentStaff(
        id_staff=id_staff,
        staff_id_user=id_staff,
        staff_rut=rut,
        staff_birth_date=date(2001, 5, 20),
        staff_enrollment_number=f"2021{id_staff:04d}",
        staff_status=StaffStatus.APPROVED,
        staff_id_degree=1,
    )
    student_staff.user = user

    participation = ActivityStaff(
        id_activity_staff=id_staff,
        act_staff_id_activity=id_activity,
        act_staff_id_staff=id_staff,
        act_staff_attended=attended,
        act_staff_assigned_at=datetime(2026, 11, 1, 9, 0, tzinfo=UTC),
        act_staff_attendance_at=(
            datetime(2026, 11, 10, 13, 0, tzinfo=UTC) if attended is not None else None
        ),
    )
    participation.student_staff = student_staff
    return participation


def test_compute_activity_duration_hours() -> None:
    """Valida el cálculo de duración en horas redondeado a dos decimales."""
    # 3.5 horas
    act_1 = create_sample_activity(
        start=datetime(2026, 11, 10, 10, 0, tzinfo=UTC),
        end=datetime(2026, 11, 10, 13, 30, tzinfo=UTC),
    )
    assert AttendanceService.compute_activity_duration_hours(act_1) == 3.5

    # 1.25 horas (1 hora y 15 minutos)
    act_2 = create_sample_activity(
        start=datetime(2026, 11, 10, 14, 0, tzinfo=UTC),
        end=datetime(2026, 11, 10, 15, 15, tzinfo=UTC),
    )
    assert AttendanceService.compute_activity_duration_hours(act_2) == 1.25

    # 0 horas (misma hora inicio y fin)
    act_3 = create_sample_activity(
        start=datetime(2026, 11, 10, 10, 0, tzinfo=UTC),
        end=datetime(2026, 11, 10, 10, 0, tzinfo=UTC),
    )
    assert AttendanceService.compute_activity_duration_hours(act_3) == 0.0


def test_validate_activity() -> None:
    """Verifica validación de existencia y estado cancelado de la actividad."""
    # Actividad None -> 404
    with pytest.raises(HTTPException) as exc_404:
        AttendanceService._validate_activity(None, "act-missing")
    assert exc_404.value.status_code == 404
    assert "no encontrada" in exc_404.value.detail.lower()

    # Actividad CANCELLED con check_cancelled=True -> 400
    cancelled_act = create_sample_activity(
        activity_id="act-canc", status=ActivityStatus.CANCELLED
    )
    with pytest.raises(HTTPException) as exc_400:
        AttendanceService._validate_activity(
            cancelled_act, "act-canc", check_cancelled=True
        )
    assert exc_400.value.status_code == 400
    assert "cancelada" in exc_400.value.detail.lower()

    # Actividad CANCELLED con check_cancelled=False -> permitida para consulta
    AttendanceService._validate_activity(
        cancelled_act, "act-canc", check_cancelled=False
    )

    # Actividad normal programada -> permitida
    scheduled_act = create_sample_activity(status=ActivityStatus.SCHEDULED)
    AttendanceService._validate_activity(scheduled_act, "act-test-100")


def test_validate_staff_assignments() -> None:
    """Verifica validación de pertenencia de laborantes al lote de actualización."""
    valid_ids = {1, 2, 3}

    # Asignaciones válidas
    valid_items = [
        AttendanceItemUpdate(id_staff=1, attended=True),
        AttendanceItemUpdate(id_staff=2, attended=False),
    ]
    AttendanceService._validate_staff_assignments(valid_ids, valid_items)

    # Laborante no asignado -> 400
    invalid_items = [AttendanceItemUpdate(id_staff=99, attended=True)]
    with pytest.raises(HTTPException) as exc_unassigned:
        AttendanceService._validate_staff_assignments(valid_ids, invalid_items)
    assert exc_unassigned.value.status_code == 400
    assert "99" in exc_unassigned.value.detail


def test_build_attendance_summary() -> None:
    """Verifica cómputo de métricas resumidas y mapeo a DTOs."""
    act = create_sample_activity(
        start=datetime(2026, 11, 10, 10, 0, tzinfo=UTC),
        end=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
    )
    s1 = create_sample_activity_staff(id_staff=1, attended=True)
    s2 = create_sample_activity_staff(id_staff=2, attended=False)
    s3 = create_sample_activity_staff(id_staff=3, attended=None)

    recs, total_ass, total_att, duration = AttendanceService._build_attendance_summary(
        act, [s1, s2, s3]
    )
    assert duration == 2.0
    assert total_ass == 3
    assert total_att == 1
    assert len(recs) == 3

    assert recs[0].id_staff == 1
    assert recs[0].hours_worked == 2.0
    assert recs[0].attended is True

    assert recs[1].id_staff == 2
    assert recs[1].hours_worked == 0.0
    assert recs[1].attended is False

    assert recs[2].id_staff == 3
    assert recs[2].hours_worked == 0.0
    assert recs[2].attended is None


@pytest.mark.anyio
async def test_get_attendance_service_flow() -> None:
    """Verifica el flujo completo de consulta en AttendanceService."""
    mock_session = AsyncMock()
    service = AttendanceService(mock_session)

    activity = create_sample_activity(activity_id="act-flow-1")
    staff_1 = create_sample_activity_staff(id_staff=1, attended=True)

    with (
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
            new_callable=AsyncMock,
        ) as mock_get_act,
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_staff_list",
            new_callable=AsyncMock,
        ) as mock_get_staff,
    ):
        mock_get_act.return_value = activity
        mock_get_staff.return_value = [staff_1]

        result = await service.get_attendance("act-flow-1")

    assert result.id_activity == "act-flow-1"
    assert result.total_assigned == 1
    assert result.total_attended == 1
    assert len(result.staff) == 1
    assert result.staff[0].hours_worked == 3.5


@pytest.mark.anyio
async def test_update_attendance_service_commit_flow() -> None:
    """Verifica el flujo de actualización por lote con commit explícito."""
    mock_session = AsyncMock()
    service = AttendanceService(mock_session)

    activity = create_sample_activity(activity_id="act-commit-1")
    staff_1 = create_sample_activity_staff(id_staff=1, attended=None)

    with (
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
            new_callable=AsyncMock,
        ) as mock_get_act,
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_staff_list",
            new_callable=AsyncMock,
        ) as mock_get_staff,
    ):
        mock_get_act.return_value = activity
        mock_get_staff.return_value = [staff_1]

        updates = ActivityAttendanceBatchUpdateRequest(
            items=[AttendanceItemUpdate(id_staff=1, attended=True)]
        )
        response = await service.update_attendance("act-commit-1", updates)

    assert response.updated_count == 1
    assert mock_session.commit.called
    assert response.items[0].attended is True
    assert response.items[0].hours_worked == 3.5


@pytest.mark.anyio
async def test_update_attendance_service_rollback_on_db_error() -> None:
    """Verifica que ante un fallo de base de datos se ejecute rollback y retorne 500."""
    mock_session = AsyncMock()
    mock_session.commit.side_effect = RuntimeError("Conexión perdida con la BD")
    service = AttendanceService(mock_session)

    activity = create_sample_activity(activity_id="act-err-1")
    staff_1 = create_sample_activity_staff(id_staff=1, attended=None)

    with (
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
            new_callable=AsyncMock,
        ) as mock_get_act,
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_staff_list",
            new_callable=AsyncMock,
        ) as mock_get_staff,
    ):
        mock_get_act.return_value = activity
        mock_get_staff.return_value = [staff_1]

        updates = ActivityAttendanceBatchUpdateRequest(
            items=[AttendanceItemUpdate(id_staff=1, attended=True)]
        )
        with pytest.raises(HTTPException) as exc_info:
            await service.update_attendance("act-err-1", updates)

    assert exc_info.value.status_code == 500
    assert mock_session.rollback.called


@pytest.mark.anyio
async def test_update_attendance_service_empty_items() -> None:
    """Verifica que si la lista de items está vacía se lance HTTPException 400."""
    mock_session = AsyncMock()
    service = AttendanceService(mock_session)

    with pytest.raises(HTTPException) as exc_info:
        await service.update_attendance("act-empty-1", [])

    assert exc_info.value.status_code == 400
    assert "no puede estar vacía" in exc_info.value.detail.lower()
