"""Pruebas de integración HTTP para los endpoints de personal laborante.

Valida las rutas `/status`, `/me`, `/{staff_id}/status` y `/` sobre `/api/student-staff`
con TestClient, verificación de permisos por rol y control de inyección de dependencias.
"""

from collections.abc import Generator
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import auth_guard, coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.student_staff.models.student_staff_model import StaffStatus
from app.modules.student_staff.schemas.student_staff_schema import (
    StaffProfileResponse,
    StaffProfileStatus,
)


@pytest.fixture
def mock_student_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de laborante."""
    return FirebaseUserSchema(
        uid="firebase-uid-123",
        email="laborante@ufromail.cl",
        name="Estudiante Laborante",
    )


@pytest.fixture
def mock_coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-123",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )


@pytest.fixture
def mock_db() -> AsyncMock:
    """Genera mock de sesión de base de datos."""
    return AsyncMock()


@pytest.fixture
def client() -> Generator[TestClient]:
    """Cliente de pruebas con limpieza garantizada de dependency_overrides."""
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


def test_staff_module_status_endpoint(client: TestClient) -> None:
    """Valida el endpoint de verificación de operatividad del módulo student_staff."""
    response = client.get("/api/student-staff/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "student_staff" in data["message"]


def test_get_my_staff_profile_endpoint(
    client: TestClient,
    mock_student_user: FirebaseUserSchema,
    mock_db: AsyncMock,
) -> None:
    """Valida el endpoint GET /api/student-staff/me usando dependencias simuladas."""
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

    with patch(
        "app.modules.student_staff.services.student_staff_service.StaffService.get_my_profile",
        new_callable=AsyncMock,
    ) as mock_get_profile:
        mock_get_profile.return_value = expected_response
        app.dependency_overrides[auth_guard] = lambda: mock_student_user
        app.dependency_overrides[get_db] = lambda: mock_db

        response = client.get("/api/student-staff/me")
        assert response.status_code == 200
        data = response.json()
        assert data["id_staff"] == 5
        assert data["status"] == "pendiente"
        assert data["user_email"] == "laborante@ufromail.cl"


def test_update_staff_status_endpoint(
    client: TestClient,
    mock_coordinator_user: FirebaseUserSchema,
    mock_db: AsyncMock,
) -> None:
    """Valida el endpoint PATCH /api/student-staff/{staff_id}/status para coordinadores."""
    expected_response = StaffProfileResponse(
        id_staff=8,
        user_email="laborante@ufromail.cl",
        user_name="Laborante",
        status=StaffProfileStatus.APPROVED,
    )

    with patch(
        "app.modules.student_staff.services.student_staff_service.StaffService.update_status",
        new_callable=AsyncMock,
    ) as mock_update_status:
        mock_update_status.return_value = expected_response
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator_user
        app.dependency_overrides[get_db] = lambda: mock_db

        response = client.patch(
            "/api/student-staff/8/status",
            json={"status": "aprobado"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["id_staff"] == 8
        assert data["status"] == "aprobado"


def test_get_all_staff_endpoint_success(
    client: TestClient,
    mock_coordinator_user: FirebaseUserSchema,
    mock_db: AsyncMock,
) -> None:
    """Valida el endpoint GET /api/student-staff/ sin filtros para coordinadores."""
    mock_staff_list = [
        StaffProfileResponse(
            id_staff=1,
            user_email="laborante1@ufromail.cl",
            user_name="Ana",
            user_lastname="López",
            status=StaffProfileStatus.APPROVED,
            rut="11111111-1",
        ),
        StaffProfileResponse(
            id_staff=2,
            user_email="laborante2@ufromail.cl",
            user_name="Carlos",
            user_lastname="Gómez",
            status=StaffProfileStatus.PENDING,
            rut="22222222-2",
        ),
    ]

    with patch(
        "app.modules.student_staff.services.student_staff_service.StaffService.get_all_staff",
        new_callable=AsyncMock,
    ) as mock_get_all:
        mock_get_all.return_value = mock_staff_list
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator_user
        app.dependency_overrides[get_db] = lambda: mock_db

        response = client.get("/api/student-staff/")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 2
        assert data[0]["id_staff"] == 1
        assert data[0]["status"] == "aprobado"
        assert data[1]["id_staff"] == 2
        assert data[1]["status"] == "pendiente"
        mock_get_all.assert_called_once_with(statuses=None)


def test_get_all_staff_endpoint_with_single_status_filter(
    client: TestClient,
    mock_coordinator_user: FirebaseUserSchema,
    mock_db: AsyncMock,
) -> None:
    """Valida el endpoint GET /api/student-staff/?status=pendiente con filtro único."""
    mock_staff_list = [
        StaffProfileResponse(
            id_staff=2,
            user_email="laborante2@ufromail.cl",
            user_name="Carlos",
            user_lastname="Gómez",
            status=StaffProfileStatus.PENDING,
            rut="22222222-2",
        ),
    ]

    with patch(
        "app.modules.student_staff.services.student_staff_service.StaffService.get_all_staff",
        new_callable=AsyncMock,
    ) as mock_get_all:
        mock_get_all.return_value = mock_staff_list
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator_user
        app.dependency_overrides[get_db] = lambda: mock_db

        response = client.get("/api/student-staff/?status=pendiente")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["status"] == "pendiente"
        mock_get_all.assert_called_once_with(statuses=[StaffStatus.PENDING])


def test_get_all_staff_endpoint_with_multiple_status_filters(
    client: TestClient,
    mock_coordinator_user: FirebaseUserSchema,
    mock_db: AsyncMock,
) -> None:
    """Valida el endpoint GET /api/student-staff/?status=pendiente&status=aprobado con múltiples filtros."""
    with patch(
        "app.modules.student_staff.services.student_staff_service.StaffService.get_all_staff",
        new_callable=AsyncMock,
    ) as mock_get_all:
        mock_get_all.return_value = []
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator_user
        app.dependency_overrides[get_db] = lambda: mock_db

        response = client.get("/api/student-staff/?status=pendiente&status=aprobado")
        assert response.status_code == 200
        mock_get_all.assert_called_once_with(
            statuses=[StaffStatus.PENDING, StaffStatus.APPROVED]
        )


def test_get_all_staff_endpoint_unauthorized(client: TestClient) -> None:
    """Valida que un usuario sin token reciba 401/403 al intentar listar laborantes."""
    response = client.get("/api/student-staff/")
    assert response.status_code in (401, 403)
