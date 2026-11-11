"""Pruebas de validación de los esquemas Pydantic de disponibilidad."""

from datetime import UTC, datetime, time
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    AvailabilityCheckRequest,
    ClassBlockCreate,
    ScheduleUpdate,
    StaffAvailabilityResult,
)
from app.shared.time_utils import SANTIAGO_TZ


def _block_create(**overrides) -> ClassBlockCreate:
    """Construye un bloque válido con la posibilidad de sobrescribir campos."""
    data = {
        "block_subject_name": "Cálculo I",
        "block_subject_code": "MAT101",
        "block_weekday": 1,
        "block_start_time": time(8, 0),
        "block_end_time": time(9, 30),
    }
    data.update(overrides)
    return ClassBlockCreate(**data)


def test_class_block_valid() -> None:
    """Un bloque con horas coherentes se construye correctamente."""
    block = _block_create()

    assert block.block_subject_code == "MAT101"
    assert block.block_start_time == time(8, 0)


def test_class_block_rejects_end_before_start() -> None:
    """La hora de término debe ser posterior a la de inicio."""
    with pytest.raises(ValidationError):
        _block_create(block_start_time=time(10, 0), block_end_time=time(9, 0))


def test_class_block_rejects_equal_start_and_end() -> None:
    """Un bloque de duración cero no es válido."""
    with pytest.raises(ValidationError):
        _block_create(block_start_time=time(10, 0), block_end_time=time(10, 0))


@pytest.mark.parametrize("weekday", [0, 8])
def test_class_block_rejects_invalid_weekday(weekday: int) -> None:
    """El día de la semana debe estar entre 1 y 7."""
    with pytest.raises(ValidationError):
        _block_create(block_weekday=weekday)


def test_availability_request_normalizes_naive_datetimes() -> None:
    """Las fechas sin zona se asumen en hora de Santiago."""
    request = AvailabilityCheckRequest(
        start_datetime=datetime(2026, 11, 10, 10, 0),
        end_datetime=datetime(2026, 11, 10, 12, 0),
    )

    assert request.start_datetime.tzinfo is SANTIAGO_TZ
    assert request.end_datetime.tzinfo is SANTIAGO_TZ
    assert request.year is None
    assert request.semester is None


def test_availability_request_converts_aware_datetimes() -> None:
    """Las fechas con zona se convierten a Santiago."""
    request = AvailabilityCheckRequest(
        start_datetime=datetime(2026, 11, 10, 13, 0, tzinfo=UTC),
        end_datetime=datetime(2026, 11, 10, 15, 0, tzinfo=UTC),
    )

    assert request.start_datetime.hour == 10
    assert request.start_datetime.tzinfo is SANTIAGO_TZ


def test_availability_request_rejects_inverted_range() -> None:
    """El término debe ser posterior al inicio."""
    with pytest.raises(ValidationError):
        AvailabilityCheckRequest(
            start_datetime=datetime(2026, 11, 10, 12, 0),
            end_datetime=datetime(2026, 11, 10, 10, 0),
        )


def test_availability_request_rejects_equal_range() -> None:
    """Un rango de duración cero no es válido."""
    with pytest.raises(ValidationError):
        AvailabilityCheckRequest(
            start_datetime=datetime(2026, 11, 10, 10, 0),
            end_datetime=datetime(2026, 11, 10, 10, 0),
        )


@pytest.mark.parametrize("year", [1999, 2101])
def test_availability_request_rejects_year_out_of_range(year: int) -> None:
    """El año académico debe estar entre 2000 y 2100."""
    with pytest.raises(ValidationError):
        AvailabilityCheckRequest(
            start_datetime=datetime(2026, 11, 10, 10, 0),
            end_datetime=datetime(2026, 11, 10, 12, 0),
            year=year,
        )


@pytest.mark.parametrize("semester", [0, 3])
def test_availability_request_rejects_semester_out_of_range(semester: int) -> None:
    """El semestre solo puede ser 1 o 2."""
    with pytest.raises(ValidationError):
        AvailabilityCheckRequest(
            start_datetime=datetime(2026, 11, 10, 10, 0),
            end_datetime=datetime(2026, 11, 10, 12, 0),
            semester=semester,
        )


def test_availability_request_accepts_valid_year_and_semester() -> None:
    """Los valores de año y semestre en rango se conservan."""
    request = AvailabilityCheckRequest(
        start_datetime=datetime(2026, 11, 10, 10, 0),
        end_datetime=datetime(2026, 11, 10, 12, 0),
        year=2026,
        semester=2,
    )

    assert request.year == 2026
    assert request.semester == 2


def test_staff_availability_result_defaults_has_schedule_true() -> None:
    """Por compatibilidad, un resultado asume horario existente."""
    result = StaffAvailabilityResult(id_staff=1, is_busy=False)

    assert result.has_schedule is True
    assert result.overlapping_blocks == []
    assert result.staff_name is None
    assert result.staff_email is None


def test_staff_availability_result_accepts_missing_schedule() -> None:
    """Se puede marcar explícitamente la ausencia de horario."""
    result = StaffAvailabilityResult(id_staff=1, is_busy=False, has_schedule=False)

    assert result.has_schedule is False


def test_schedule_update_defaults_empty_blocks() -> None:
    """La actualización manual parte sin bloques ni comentario."""
    update = ScheduleUpdate()

    assert update.blocks == []
    assert update.schedule_comments is None


def test_academic_schedule_response_from_attributes() -> None:
    """El esquema de respuesta se construye desde un objeto ORM-like."""
    block = SimpleNamespace(
        id_block=1,
        block_id_schedule=7,
        block_subject_name="Cálculo I",
        block_subject_code="MAT101",
        block_weekday=1,
        block_start_time=time(8, 0),
        block_end_time=time(9, 30),
    )
    schedule = SimpleNamespace(
        id_schedule=7,
        schedule_id_staff=1,
        schedule_semester=2,
        schedule_year=2026,
        schedule_uploaded_at=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
        schedule_comments="nota",
        class_blocks=[block],
    )

    response = AcademicScheduleResponse.model_validate(schedule)

    assert response.id_schedule == 7
    assert response.class_blocks[0].block_subject_code == "MAT101"
