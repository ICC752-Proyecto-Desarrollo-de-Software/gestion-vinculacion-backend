"""Pruebas de integración HTTP para los endpoints de convocatorias y postulaciones.

Valida el mapeo de rutas `/api/application-call`, códigos de estado, validación de payloads
con Pydantic y autorización por roles (coordinador y personal laborante).
"""

from collections.abc import Generator
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.application_call.models.application_call_model import CallStatus
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
)
from app.modules.application_call.schemas.application_call_schema import (
    ApplicationCallResponse,
    AvailableCallResponse,
    CallApplicationResponse,
    CallCounts,
    MyActivityResponse,
)


@pytest.fixture
def client() -> Generator[TestClient]:
    """Cliente de pruebas con limpieza de overrides al finalizar."""
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def student_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de laborante."""
    return FirebaseUserSchema(
        uid="student-uid",
        email="laborante@ufromail.cl",
        name="Estudiante Laborante",
    )


@pytest.fixture
def coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-uid",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )


def _call_response(
    call_status: CallStatus = CallStatus.OPEN,
) -> ApplicationCallResponse:
    """Construye un DTO de convocatoria válido para las respuestas simuladas."""
    return ApplicationCallResponse(
        id_call=1,
        activity_id="act-001",
        call_status=call_status,
        call_created_at=datetime.now(UTC),
        degree_ids=[],
        counts=CallCounts(),
    )


def _application_response() -> CallApplicationResponse:
    """Construye un DTO de postulación válido para las respuestas simuladas."""
    return CallApplicationResponse(
        id_application=100,
        id_call=1,
        staff_id=10,
        status=ApplicationStatus.ACCEPTED,
        responded_at=datetime.now(UTC),
        staff_name="Estudiante",
        staff_email="laborante@ufromail.cl",
        degree_name="Ingeniería Civil Informática",
    )


def _available_call_response() -> AvailableCallResponse:
    """Construye un DTO de convocatoria disponible para las respuestas simuladas."""
    return AvailableCallResponse(
        id_call=1,
        activity_id="act-001",
        call_status=CallStatus.OPEN,
        call_created_at=datetime.now(UTC),
        degree_ids=[1],
        my_status=None,
    )


def _my_activity_response(
    activity_id: str = "act-001",
    attended: bool | None = None,
    call_status: CallStatus | None = CallStatus.OPEN,
) -> MyActivityResponse:
    """Construye un DTO de actividad asignada para las respuestas simuladas."""
    return MyActivityResponse(
        activity_id=activity_id,
        assigned_at=datetime.now(UTC),
        attended=attended,
        call_status=call_status,
    )


def test_module_status_endpoint(client: TestClient) -> None:
    """Valida que GET /status responda 200 sin requerir autenticación."""
    response = client.get("/api/application-call/status")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert "application_call" in response.json()["message"]


def test_create_call_requires_auth(client: TestClient) -> None:
    """Valida que POST / sin token sea rechazado por el esquema Bearer con 401."""
    response = client.post(
        "/api/application-call/",
        json={"activity_id": "act-001", "degree_ids": None},
    )

    assert response.status_code == 401


def test_create_call_success(
    client: TestClient,
    coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que POST / con coordinador delegue en el servicio y responda 201."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.create_call = AsyncMock(return_value=_call_response())

        response = client.post(
            "/api/application-call/",
            json={"activity_id": "act-001", "degree_ids": None},
        )

        assert response.status_code == 201
        assert response.json()["id_call"] == 1
        assert response.json()["call_status"] == "abierta"
        mock_service.return_value.create_call.assert_awaited_once()


def test_create_call_invalid_body(
    client: TestClient,
    coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que POST / sin activity_id falle en validación Pydantic con 422."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    response = client.post("/api/application-call/", json={"degree_ids": None})

    assert response.status_code == 422


def test_list_calls_success(
    client: TestClient,
    coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que GET / con rol coordinador retorne la lista de convocatorias."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.list_calls = AsyncMock(
            return_value=[_call_response()]
        )

        response = client.get("/api/application-call/")

        assert response.status_code == 200
        assert len(response.json()) == 1
        mock_service.return_value.list_calls.assert_awaited_once()


def test_create_application_success(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que POST /{call_id}/applications con laborante delegue y responda 201."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.create_application = AsyncMock(
            return_value=_application_response()
        )

        response = client.post(
            "/api/application-call/1/applications",
            json={"status": "aceptada"},
        )

        assert response.status_code == 201
        assert response.json()["id_application"] == 100
        assert response.json()["status"] == "aceptada"
        mock_service.return_value.create_application.assert_awaited_once()
        args = mock_service.return_value.create_application.await_args.args
        assert args[1] == 1


def test_confirm_selection_success(
    client: TestClient,
    coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que PATCH /{call_id}/applications confirme selección y retorne 200."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.confirm_selection = AsyncMock(
            return_value=_call_response(CallStatus.CLOSED)
        )

        response = client.patch(
            "/api/application-call/1/applications",
            json={"selected_ids": [100]},
        )

        assert response.status_code == 200
        assert response.json()["call_status"] == "cerrada"
        mock_service.return_value.confirm_selection.assert_awaited_once()


def test_update_application_status_success(
    client: TestClient,
    coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que PATCH /{call_id}/applications/{id} actualice estado con 200."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.update_application_status = AsyncMock(
            return_value=_application_response()
        )

        response = client.patch(
            "/api/application-call/1/applications/100",
            json={"status": "seleccionada"},
        )

        assert response.status_code == 200
        assert response.json()["id_application"] == 100
        mock_service.return_value.update_application_status.assert_awaited_once()


def test_list_available_calls_success(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /available con laborante devuelva sus convocatorias disponibles."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.list_available_calls = AsyncMock(
            return_value=[_available_call_response()]
        )

        response = client.get("/api/application-call/available")

        assert response.status_code == 200
        assert len(response.json()) == 1
        assert response.json()[0]["id_call"] == 1
        assert response.json()[0]["degree_ids"] == [1]
        mock_service.return_value.list_available_calls.assert_awaited_once()


def test_list_available_calls_requires_auth(client: TestClient) -> None:
    """Valida que GET /available sin autenticación sea rechazado con 401."""
    response = client.get("/api/application-call/available")

    assert response.status_code == 401


def test_list_available_route_not_shadowed_by_call_id(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /available se resuelva antes de /{call_id} sin llamar a get_call."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.list_available_calls = AsyncMock(return_value=[])
        mock_service.return_value.get_call = AsyncMock()

        response = client.get("/api/application-call/available")

        assert response.status_code == 200
        mock_service.return_value.get_call.assert_not_awaited()


def test_list_my_activities_success(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /my-activities retorne la lista de actividades asignadas del laborante."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.list_my_activities = AsyncMock(
            return_value=[
                _my_activity_response("act-001", attended=None),
                _my_activity_response(
                    "act-002", attended=True, call_status=CallStatus.CLOSED
                ),
                _my_activity_response("act-003", attended=False, call_status=None),
            ]
        )

        response = client.get("/api/application-call/my-activities")

        assert response.status_code == 200
        body = response.json()
        assert [item["activity_id"] for item in body] == [
            "act-001",
            "act-002",
            "act-003",
        ]
        assert [item["call_status"] for item in body] == ["abierta", "cerrada", None]
        assert [item["attended"] for item in body] == [None, True, False]
        mock_service.return_value.list_my_activities.assert_awaited_once()


def test_list_my_activities_requires_auth(client: TestClient) -> None:
    """Valida que GET /my-activities sin autenticación sea rechazado con 401."""
    response = client.get("/api/application-call/my-activities")

    assert response.status_code == 401


def test_list_my_activities_route_not_shadowed_by_call_id(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /my-activities se resuelva antes de /{call_id} sin llamar a get_call."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_service:
        mock_service.return_value.list_my_activities = AsyncMock(return_value=[])
        mock_service.return_value.get_call = AsyncMock()

        response = client.get("/api/application-call/my-activities")

        assert response.status_code == 200
        mock_service.return_value.get_call.assert_not_awaited()
