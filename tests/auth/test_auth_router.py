"""Pruebas de integración HTTP para los endpoints de autenticación.

Valida las rutas `/api/auth/status` y `/api/auth/verify` utilizando TestClient,
inyección de dependencias con overrides y verificación de respuestas con UserResponse.
"""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import auth_guard
from app.auth.models.role_model import Role
from app.auth.models.user_model import User
from app.auth.schemas.auth_schema import FirebaseUserSchema, RoleEnum
from app.core.database.session import get_db
from app.main import app


@pytest.fixture
def client() -> Generator[TestClient]:
    """Cliente de pruebas con limpieza de dependencias sobrescritas."""
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def mock_firebase_user() -> FirebaseUserSchema:
    """Genera usuario autenticado simulado."""
    return FirebaseUserSchema(
        uid="auth-uid-123",
        email="laborante@ufromail.cl",
        name="Estudiante Laborante",
    )


def test_auth_status_endpoint(client: TestClient) -> None:
    """Valida el endpoint de verificación de operatividad /api/auth/status."""
    response = client.get("/api/auth/status")
    assert response.status_code == 200
    assert "El módulo de autenticación está funcionando correctamente." in response.text


def test_auth_verify_endpoint_unauthorized(client: TestClient) -> None:
    """Valida que GET /api/auth/verify sin credenciales sea rechazado con 401."""
    response = client.get("/api/auth/verify")
    assert response.status_code == 401


def test_auth_verify_endpoint_success(
    client: TestClient,
    mock_firebase_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /api/auth/verify retorne UserResponse para un usuario autenticado."""
    mock_db = AsyncMock()
    fake_role = Role(id_role=2, role_type="laborante")
    fake_user = User(
        id_user=1,
        user_name="Estudiante",
        user_lastname="Laborante",
        user_email="laborante@ufromail.cl",
        user_id_role=2,
    )
    fake_user.role = fake_role

    app.dependency_overrides[auth_guard] = lambda: mock_firebase_user
    app.dependency_overrides[get_db] = lambda: mock_db

    with patch(
        "app.auth.repositories.auth_repository.get_user_by_email",
        new_callable=AsyncMock,
        return_value=fake_user,
    ):
        response = client.get("/api/auth/verify")

    assert response.status_code == 200
    data = response.json()
    assert data["email"] == "laborante@ufromail.cl"
    assert data["role"] == RoleEnum.STUDENT_STAFF.value
