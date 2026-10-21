"""Pruebas unitarias para el módulo student_staff y el desacoplamiento con auth.

Valida esquemas Pydantic, serialización y endpoints del router /api/student-staff.
"""

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import auth_guard, coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema, RoleEnum, UserResponse
from app.core.database.session import get_db
from app.main import app
from app.modules.student_staff.schemas.student_staff_schema import (
    DegreeInfo,
    StaffProfileCreate,
    StaffProfileResponse,
    StaffProfileStatus,
    StaffStatusUpdate,
)


@pytest.fixture
def sample_staff_payload():
    """Genera datos de prueba válidos para el registro de un laborante."""
    return StaffProfileCreate(
        rut="12345678-9",
        birth_date=date(2001, 5, 20),
        enrollment_number="20230001",
        id_degree=1,
        phone="+56912345678",
    )


def test_staff_profile_create_schema(sample_staff_payload):
    """Valida la creación y tipos de campos en StaffProfileCreate."""
    assert sample_staff_payload.rut == "12345678-9"
    assert sample_staff_payload.id_degree == 1
    assert sample_staff_payload.birth_date == date(2001, 5, 20)
    assert sample_staff_payload.phone == "+56912345678"


def test_staff_profile_response_schema():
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
    assert response.degree.faculty_alias == "FICA"


def test_staff_status_update_schema():
    """Valida el esquema de actualización de estado para coordinadores."""
    update = StaffStatusUpdate(status=StaffProfileStatus.APPROVED)
    assert update.status == StaffProfileStatus.APPROVED
    assert update.status.value == "aprobado"


def test_user_response_without_status():
    """Valida que UserResponse ya no expone el campo de estado de laborante."""
    resp = UserResponse(
        email="test@ufromail.cl",
        name="Test User",
        role=RoleEnum.STUDENT_STAFF,
    )
    assert resp.email == "test@ufromail.cl"
    assert resp.role == RoleEnum.STUDENT_STAFF
    assert not hasattr(resp, "status") or getattr(resp, "status", None) is None


def test_staff_module_status_endpoint():
    """Valida el endpoint de verificación de operatividad del módulo student_staff."""
    client = TestClient(app)
    response = client.get("/api/student-staff/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "student_staff" in data["message"]


def test_get_my_staff_profile_endpoint():
    """Valida el endpoint GET /api/student-staff/me usando dependencias simuladas."""
    mock_user = FirebaseUserSchema(
        uid="firebase-uid-123",
        email="laborante@ufromail.cl",
        name="Estudiante Laborante",
    )
    mock_db = AsyncMock()

    expected_response = StaffProfileResponse(
        id_staff=5,
        user_email="laborante@ufromail.cl",
        user_name="Estudiante",
        user_lastname="Laborante",
        status=StaffProfileStatus.PENDING,
        rut="12345678-9",
        birth_date=date(2001, 1, 1),
        enrollment_number="20230001",
    )

    with (
        patch(
            "app.modules.student_staff.services.student_staff_service.StaffService.get_my_profile",
            new_callable=AsyncMock,
        ) as mock_get_profile,
    ):
        mock_get_profile.return_value = expected_response
        app.dependency_overrides[auth_guard] = lambda: mock_user
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get("/api/student-staff/me")
            assert response.status_code == 200
            data = response.json()
            assert data["id_staff"] == 5
            assert data["status"] == "pendiente"
            assert data["user_email"] == "laborante@ufromail.cl"
        finally:
            app.dependency_overrides.clear()


def test_update_staff_status_endpoint():
    """Valida el endpoint PATCH /api/student-staff/{staff_id}/status para coordinadores."""
    mock_coordinator = FirebaseUserSchema(
        uid="coord-123",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )
    mock_db = AsyncMock()

    expected_response = StaffProfileResponse(
        id_staff=8,
        user_email="laborante@ufromail.cl",
        user_name="Laborante",
        status=StaffProfileStatus.APPROVED,
    )

    with (
        patch(
            "app.modules.student_staff.services.student_staff_service.StaffService.update_status",
            new_callable=AsyncMock,
        ) as mock_update_status,
    ):
        mock_update_status.return_value = expected_response
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.patch(
                "/api/student-staff/8/status",
                json={"status": "aprobado"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["id_staff"] == 8
            assert data["status"] == "aprobado"
        finally:
            app.dependency_overrides.clear()
