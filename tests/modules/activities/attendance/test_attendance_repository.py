"""Pruebas para las operaciones de persistencia y mutación en attendance_repository.

Verifica la actualización en memoria sobre el Identity Map de SQLAlchemy
y las operaciones por lote con y sin registros precargados.
"""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, patch

import pytest

from app.auth.models.user_model import User
from app.modules.activities.repositories.attendance_repository import (
    AttendanceRepository,
    apply_attendance_updates,
    update_staff_attendance_batch,
)
from app.modules.activities.schemas.attendance_schema import AttendanceItemUpdate
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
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
    """Construye una instancia de prueba para ActivityStaff."""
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


def test_apply_attendance_updates_in_memory() -> None:
    """Verifica que apply_attendance_updates modifique correctamente los atributos en memoria."""
    staff_1 = create_sample_activity_staff(id_staff=1, attended=None)
    staff_2 = create_sample_activity_staff(id_staff=2, attended=True)
    staff_3 = create_sample_activity_staff(id_staff=3, attended=False)
    records = [staff_1, staff_2, staff_3]

    updates = [
        AttendanceItemUpdate(id_staff=1, attended=True),
        AttendanceItemUpdate(id_staff=2, attended=None),
        AttendanceItemUpdate(id_staff=3, attended=False),
        AttendanceItemUpdate(id_staff=999, attended=True),  # No presente en records
    ]

    updated = apply_attendance_updates(records, updates)

    # 3 registros coincidentes actualizados
    assert len(updated) == 3

    # Staff 1: pasó a True y fecha actualizada
    assert staff_1.act_staff_attended is True
    assert staff_1.act_staff_attendance_at is not None

    # Staff 2: pasó a None y fecha reseteada a None
    assert staff_2.act_staff_attended is None
    assert staff_2.act_staff_attendance_at is None

    # Staff 3: pasó a False y fecha actualizada
    assert staff_3.act_staff_attended is False
    assert staff_3.act_staff_attendance_at is not None


def test_apply_attendance_updates_dict_items() -> None:
    """Verifica compatibilidad de apply_attendance_updates al recibir diccionarios."""
    staff_1 = create_sample_activity_staff(id_staff=1, attended=None)
    records = [staff_1]

    updates = [{"id_staff": 1, "attended": True}]
    updated = apply_attendance_updates(records, updates)

    assert len(updated) == 1
    assert staff_1.act_staff_attended is True
    assert staff_1.act_staff_attendance_at is not None


@pytest.mark.anyio
async def test_update_staff_attendance_batch_with_preloaded_records() -> None:
    """Verifica que con records provistos no se consulte la base de datos."""
    dummy_session = AsyncMock()
    staff_1 = create_sample_activity_staff(id_staff=1, attended=None)
    records = [staff_1]

    batch_updated = await update_staff_attendance_batch(
        dummy_session,
        "act-test-100",
        [AttendanceItemUpdate(id_staff=1, attended=True)],
        records=records,
    )

    assert len(batch_updated) == 1
    assert staff_1.act_staff_attended is True
    assert not dummy_session.execute.called


@pytest.mark.anyio
async def test_update_staff_attendance_batch_fetching_records() -> None:
    """Verifica que sin records provistos se consulte get_activity_staff_list."""
    dummy_session = AsyncMock()
    staff_1 = create_sample_activity_staff(id_staff=1, attended=None)

    with patch(
        "app.modules.activities.repositories.attendance_repository.get_activity_staff_list",
        new_callable=AsyncMock,
    ) as mock_get_staff:
        mock_get_staff.return_value = [staff_1]

        batch_updated = await update_staff_attendance_batch(
            dummy_session,
            "act-test-100",
            [AttendanceItemUpdate(id_staff=1, attended=False)],
            records=None,
        )

    mock_get_staff.assert_awaited_once_with(dummy_session, "act-test-100")
    assert len(batch_updated) == 1
    assert staff_1.act_staff_attended is False


@pytest.mark.anyio
async def test_attendance_repository_class_wrapper() -> None:
    """Verifica el envoltorio AttendanceRepository orientado a objetos."""
    dummy_session = AsyncMock()
    repo = AttendanceRepository(dummy_session)

    staff_1 = create_sample_activity_staff(id_staff=1, attended=None)
    records = [staff_1]

    # apply_attendance_updates
    updated = repo.apply_attendance_updates(
        records, [AttendanceItemUpdate(id_staff=1, attended=True)]
    )
    assert len(updated) == 1
    assert staff_1.act_staff_attended is True

    # update_staff_attendance_batch
    batch_updated = await repo.update_staff_attendance_batch(
        "act-test-100",
        [AttendanceItemUpdate(id_staff=1, attended=False)],
        records=records,
    )
    assert len(batch_updated) == 1
    assert staff_1.act_staff_attended is False
