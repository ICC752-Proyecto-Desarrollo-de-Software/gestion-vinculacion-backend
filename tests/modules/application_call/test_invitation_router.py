"""Pruebas de integración HTTP para los endpoints de invitaciones directas.

Valida el mapeo de rutas `/api/application-call/invitations`, códigos de estado,
validación de payloads con Pydantic y autorización por roles.
"""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.activities.models.activity_model import ActivityStatus, ActivityType
from app.modules.application_call.models.activity_invitation_model import (
    InvitationStatus,
)
from app.modules.application_call.schemas.invitation_schema import (
    InvitationActivityResponse,
    InvitationResponse,
)
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)
from app.shared.notifications.services.email_sender_service import get_email_sender
from app.shared.notifications.services.notification_service import (
    NotificationService,
)
from tests.conftest import InMemoryEmailSender

SERVICE_PATH = (
    "app.modules.application_call.routers.invitation_router.InvitationService"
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


def _invitation_response(
    status: InvitationStatus = InvitationStatus.PENDING,
) -> InvitationResponse:
    """Construye un DTO de invitación válido para las respuestas simuladas."""
    now = datetime.now(UTC)
    return InvitationResponse(
        id_invitation=1,
        activity_id="act-001",
        staff_id=10,
        status=status,
        sent_at=now,
        responded_at=None if status == InvitationStatus.PENDING else now,
        activity=InvitationActivityResponse(
            activity_id="act-001",
            activity_type=ActivityType.TALK,
            activity_status=ActivityStatus.SCHEDULED,
            activity_start_datetime=now,
            activity_end_datetime=now + timedelta(hours=1),
            activity_hourly_payment=5000,
        ),
        staff_name="Estudiante Laborante",
        staff_email="laborante@ufromail.cl",
        degree_name="Ingeniería Civil Informática",
    )


def test_create_invitations_success(
    client: TestClient,
    coordinator_user: FirebaseUserSchema,
    memory_email_sender: InMemoryEmailSender,
) -> None:
    """Valida que POST / con coordinador delegue, inyecte Calendar y notificaciones y responda 201."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()
    app.dependency_overrides[get_email_sender] = lambda: memory_email_sender
    calendar = MagicMock(spec=CalendarService)
    app.dependency_overrides[get_calendar_service] = lambda: calendar

    with patch(SERVICE_PATH) as mock_service:
        mock_service.return_value.create_invitations = AsyncMock(
            return_value=[_invitation_response()]
        )

        response = client.post(
            "/api/application-call/invitations/",
            json={"activity_id": "act-001", "staff_ids": [10]},
        )

        assert response.status_code == 201
        assert response.json()[0]["id_invitation"] == 1
        assert response.json()[0]["status"] == "pendiente"
        mock_service.return_value.create_invitations.assert_awaited_once_with(
            "act-001", [10]
        )
        kwargs = mock_service.call_args.kwargs
        assert kwargs["calendar_service"] is calendar
        assert isinstance(kwargs["notification_service"], NotificationService)


def test_create_invitations_invalid_body(
    client: TestClient,
    coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que POST / sin laborantes falle en validación Pydantic con 422."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    response = client.post(
        "/api/application-call/invitations/",
        json={"activity_id": "act-001", "staff_ids": []},
    )

    assert response.status_code == 422


def test_list_my_invitations_success(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /me con laborante retorne sus invitaciones."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(SERVICE_PATH) as mock_service:
        mock_service.return_value.list_my_invitations = AsyncMock(
            return_value=[_invitation_response()]
        )

        response = client.get("/api/application-call/invitations/me")

        assert response.status_code == 200
        assert len(response.json()) == 1
        assert response.json()[0]["staff_email"] == "laborante@ufromail.cl"
        args = mock_service.return_value.list_my_invitations.await_args.args
        assert args[0] is student_user


def test_list_activity_invitations_success(
    client: TestClient,
    coordinator_user: FirebaseUserSchema,
) -> None:
    """Valida que GET /activity/{id} con coordinador retorne las invitaciones."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(SERVICE_PATH) as mock_service:
        mock_service.return_value.list_activity_invitations = AsyncMock(
            return_value=[_invitation_response()]
        )

        response = client.get("/api/application-call/invitations/activity/act-001")

        assert response.status_code == 200
        assert len(response.json()) == 1
        mock_service.return_value.list_activity_invitations.assert_awaited_once_with(
            "act-001"
        )


def test_respond_to_invitation_success(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que PATCH /{id} con laborante registre la respuesta y retorne 200."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    with patch(SERVICE_PATH) as mock_service:
        mock_service.return_value.respond_to_invitation = AsyncMock(
            return_value=_invitation_response(InvitationStatus.ACCEPTED)
        )

        response = client.patch(
            "/api/application-call/invitations/1",
            json={"status": "aceptada"},
        )

        assert response.status_code == 200
        assert response.json()["status"] == "aceptada"
        assert mock_service.call_args.kwargs.get("calendar_service") is not None
        assert mock_service.call_args.kwargs.get("notification_service") is not None
        args = mock_service.return_value.respond_to_invitation.await_args.args
        assert args[0] == 1
        assert args[1] is student_user
        assert args[2].status == "aceptada"


def test_respond_to_invitation_invalid_status(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que PATCH /{id} con estado inválido falle con 422."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    response = client.patch(
        "/api/application-call/invitations/1",
        json={"status": "pendiente"},
    )

    assert response.status_code == 422


def test_respond_to_invitation_invalid_id(
    client: TestClient,
    student_user: FirebaseUserSchema,
) -> None:
    """Valida que PATCH /{id} con id menor a 1 falle con 422."""
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: AsyncMock()

    response = client.patch(
        "/api/application-call/invitations/0",
        json={"status": "aceptada"},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "method, path, body",
    [
        (
            "post",
            "/api/application-call/invitations/",
            {"activity_id": "act-001", "staff_ids": [10]},
        ),
        ("get", "/api/application-call/invitations/me", None),
        ("get", "/api/application-call/invitations/activity/act-001", None),
        ("patch", "/api/application-call/invitations/1", {"status": "aceptada"}),
    ],
)
def test_invitation_endpoints_require_auth(
    client: TestClient,
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    """Valida que todos los endpoints de invitaciones rechacen sin token con 401."""
    response = client.request(method, path, json=body)

    assert response.status_code == 401
