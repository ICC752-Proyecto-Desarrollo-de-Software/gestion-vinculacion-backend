"""Pruebas unitarias para los esquemas Pydantic del módulo de personal laborante.

Valida la definición, tipos, serialización jerárquica y desacoplamiento de campos
en StaffProfileCreate, StaffProfileResponse, StaffStatusUpdate y UserResponse.
"""

from datetime import date

import pytest

from app.auth.schemas.auth_schema import RoleEnum, UserResponse
from app.modules.student_staff.schemas.student_staff_schema import (
    DegreeInfo,
    StaffProfileCreate,
    StaffProfileResponse,
    StaffProfileStatus,
    StaffStatusUpdate,
)


@pytest.fixture
def sample_staff_payload() -> StaffProfileCreate:
    """Genera datos de prueba válidos para el registro de un laborante."""
    return StaffProfileCreate(
        rut="12345678-9",
        birth_date=date(2001, 5, 20),
        enrollment_number="20230001",
        id_degree=1,
        phone="+56912345678",
    )


def test_staff_profile_create_schema(
    sample_staff_payload: StaffProfileCreate,
) -> None:
    """Valida la creación y tipos de campos en StaffProfileCreate."""
    assert sample_staff_payload.rut == "12345678-9"
    assert sample_staff_payload.id_degree == 1
    assert sample_staff_payload.birth_date == date(2001, 5, 20)
    assert sample_staff_payload.phone == "+56912345678"


def test_staff_profile_response_schema() -> None:
    """Valida la serialización de respuesta StaffProfileResponse con DegreeInfo."""
    degree_info = DegreeInfo(
        id_degree=1,
        degree_name="Ingeniería Civil Informática",
        faculty_name="Facultad de Ingeniería y Ciencias",
        faculty_alias="FICA",
    )
    response = StaffProfileResponse(
        id_staff=10,
        user_email="laborante@ufromail.cl",
        user_name="Juan",
        user_lastname="Pérez",
        status=StaffProfileStatus.APPROVED,
        rut="12345678-9",
        birth_date=date(2000, 1, 1),
        enrollment_number="20220001",
        degree=degree_info,
    )
    assert response.id_staff == 10
    assert response.status == StaffProfileStatus.APPROVED
    assert response.degree is not None
    assert response.degree.faculty_alias == "FICA"


def test_staff_status_update_schema() -> None:
    """Valida el esquema de actualización de estado para coordinadores."""
    update = StaffStatusUpdate(status=StaffProfileStatus.APPROVED)
    assert update.status == StaffProfileStatus.APPROVED
    assert update.status.value == "aprobado"


def test_user_response_without_status() -> None:
    """Valida que UserResponse ya no expone el campo de estado de laborante."""
    resp = UserResponse(
        email="test@ufromail.cl",
        name="Test User",
        role=RoleEnum.STUDENT_STAFF,
    )
    assert resp.email == "test@ufromail.cl"
    assert resp.role == RoleEnum.STUDENT_STAFF
    assert not hasattr(resp, "status") or getattr(resp, "status", None) is None
