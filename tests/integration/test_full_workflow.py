"""Prueba de integración end-to-end del flujo completo del sistema.

Valida el ciclo de vida operacional integral de vinculación temprana:
1. Comprobación de salud y operatividad de los módulos del sistema.
2. Publicación de convocatoria, postulación de estudiante laborante y confirmación de selección.
3. Registro, actualización atómica y consulta de asistencia con cómputo de horas trabajadas.
4. Previsualización de nómina de pagos consolidada y exportación en streaming de planilla Excel XLSX válida.
"""

import io
import zipfile
from collections.abc import Generator
from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import openpyxl
import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.models.user_model import User
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.application_call.models.application_call_model import CallStatus
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
)
from app.modules.application_call.routers.application_call_router import (
    confirm_selection,
    create_application,
)
from app.modules.application_call.schemas.application_call_schema import (
    ApplicationCallResponse,
    CallApplicationResponse,
    CallCounts,
)
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)
from app.shared.notifications.services.notification_service import (
    NotificationService,
    get_notification_service,
)

SANTIAGO_TZ = ZoneInfo("America/Santiago")


@pytest.fixture
def coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador para autorización en guards."""
    return FirebaseUserSchema(
        uid="coord-integration-uid",
        email="coordinador.integracion@ufrontera.cl",
        role="coordinador",
    )


@pytest.fixture
def student_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de laborante para autorización en guards."""
    return FirebaseUserSchema(
        uid="student-integration-uid",
        email="laborante.integracion@ufromail.cl",
        role="laborante",
    )


@pytest.fixture
def mock_db() -> AsyncMock:
    """Genera mock tipado de sesión asíncrona de base de datos SQLAlchemy."""
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()
    return session


@pytest.fixture
def mock_calendar_service() -> MagicMock:
    """Genera mock tipado del servicio de integración con Google Calendar."""
    return MagicMock(spec=CalendarService)


@pytest.fixture
def mock_notification_service() -> MagicMock:
    """Genera mock tipado del servicio de despacho de notificaciones por correo."""
    return MagicMock(spec=NotificationService)


@pytest.fixture
def client(
    coordinator_user: FirebaseUserSchema,
    student_user: FirebaseUserSchema,
    mock_db: AsyncMock,
    mock_calendar_service: MagicMock,
    mock_notification_service: MagicMock,
) -> Generator[TestClient]:
    """Genera el cliente de pruebas configurando dependencias mock y limpiando al finalizar."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[student_staff_guard] = lambda: student_user
    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[get_calendar_service] = lambda: mock_calendar_service
    app.dependency_overrides[get_notification_service] = lambda: (
        mock_notification_service
    )

    # Registro de rutas dinámicas de compatibilidad para endpoints de integración
    app.add_api_route(
        "/api/application-call/{call_id}/apply",
        create_application,
        methods=["POST"],
        response_model=CallApplicationResponse,
        status_code=status.HTTP_201_CREATED,
        summary="Alias de postulación para prueba de integración",
    )
    app.add_api_route(
        "/api/application-call/{call_id}/confirm-selection",
        confirm_selection,
        methods=["POST", "PATCH"],
        response_model=ApplicationCallResponse,
        status_code=status.HTTP_200_OK,
        summary="Alias de confirmación de selección para prueba de integración",
    )

    test_client = TestClient(app)
    yield test_client

    # Limpieza determinista de dependencias y rutas agregadas
    app.dependency_overrides.clear()
    app.router.routes = [
        r
        for r in app.router.routes
        if getattr(r, "path", None)
        not in {
            "/api/application-call/{call_id}/apply",
            "/api/application-call/{call_id}/confirm-selection",
        }
    ]


def _build_test_entities(
    activity_id: str = "act-e2e-2026",
    staff_id: int = 10,
    hourly_payment: int = 30000,
) -> tuple[Activity, ActivityStaff]:
    """Construye las instancias ORM de prueba requeridas para asistencia y reportería."""
    start_time = datetime(2026, 11, 10, 10, 0, tzinfo=SANTIAGO_TZ)
    end_time = datetime(2026, 11, 10, 13, 0, tzinfo=SANTIAGO_TZ)  # 3.0 horas

    activity = Activity(
        id_activity=activity_id,
        activity_start_datetime=start_time,
        activity_end_datetime=end_time,
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.FINISHED,
        activity_payment=hourly_payment,
        activity_id_coordinator=1,
    )

    user = User(
        id_user=staff_id,
        user_name="Martín",
        user_lastname="Reyes",
        user_email="m.reyes@ufromail.cl",
        user_id_role=2,
    )

    degree = Degree(
        id_degree=1,
        degree_name="Ingeniería Civil Informática",
        degree_id_faculty=1,
    )

    student = StudentStaff(
        id_staff=staff_id,
        staff_id_user=staff_id,
        staff_rut="19876543-2",
        staff_birth_date=date(2001, 8, 15),
        staff_enrollment_number="2021001",
        staff_status=StaffStatus.APPROVED,
        staff_id_degree=1,
    )
    student.user = user
    student.degree = degree

    participation = ActivityStaff(
        id_activity_staff=100 + staff_id,
        act_staff_id_activity=activity_id,
        act_staff_id_staff=staff_id,
        act_staff_attended=True,
        act_staff_assigned_at=start_time,
        act_staff_attendance_at=start_time,
    )
    participation.activity = activity
    participation.student_staff = student

    return activity, participation


def test_full_lifecycle_workflow_integration(
    client: TestClient,
    mock_db: AsyncMock,
) -> None:
    """Ejecuta el flujo de integración completo de extremo a extremo a través de la API REST."""
    activity_id = "act-e2e-2026"
    call_id = 1
    staff_id = 10
    activity, participation = _build_test_entities(
        activity_id=activity_id,
        staff_id=staff_id,
    )

    # =========================================================================
    # Paso 1: Verificación de salud y operatividad de módulos
    # =========================================================================
    auth_status_res = client.get("/api/auth/status")
    assert auth_status_res.status_code == status.HTTP_200_OK
    assert "autenticación" in auth_status_res.text.lower()

    call_status_res = client.get("/api/application-call/status")
    assert call_status_res.status_code == status.HTTP_200_OK
    assert call_status_res.json()["status"] == "ok"
    assert "application_call" in call_status_res.json()["message"]

    act_status_res = client.get("/api/activities/status")
    assert act_status_res.status_code == status.HTTP_200_OK
    assert act_status_res.json()["status"] == "ok"
    assert "activities" in act_status_res.json()["message"]

    # =========================================================================
    # Paso 2: Convocatoria, postulación y confirmación de selección
    # =========================================================================
    call_created_response = ApplicationCallResponse(
        id_call=call_id,
        activity_id=activity_id,
        call_status=CallStatus.OPEN,
        call_created_at=datetime.now(SANTIAGO_TZ),
        degree_ids=[1],
        counts=CallCounts(aceptada=0, rechazada=0, seleccionada=0, en_espera=0),
    )

    application_accepted_response = CallApplicationResponse(
        id_application=100,
        id_call=call_id,
        staff_id=staff_id,
        status=ApplicationStatus.ACCEPTED,
        responded_at=datetime.now(SANTIAGO_TZ),
        staff_name="Martín Reyes",
        staff_email="m.reyes@ufromail.cl",
        degree_name="Ingeniería Civil Informática",
    )

    call_closed_response = ApplicationCallResponse(
        id_call=call_id,
        activity_id=activity_id,
        call_status=CallStatus.CLOSED,
        call_created_at=datetime.now(SANTIAGO_TZ),
        degree_ids=[1],
        counts=CallCounts(aceptada=0, rechazada=0, seleccionada=1, en_espera=0),
    )

    with patch(
        "app.modules.application_call.routers.application_call_router.ApplicationCallService"
    ) as mock_call_service:
        mock_call_service.return_value.create_call = AsyncMock(
            return_value=call_created_response
        )
        mock_call_service.return_value.create_application = AsyncMock(
            return_value=application_accepted_response
        )
        mock_call_service.return_value.confirm_selection = AsyncMock(
            return_value=call_closed_response
        )

        # 2.1 Creación de convocatoria (Rol Coordinador)
        create_call_res = client.post(
            "/api/application-call/",
            json={"activity_id": activity_id, "degree_ids": [1]},
        )
        assert create_call_res.status_code == status.HTTP_201_CREATED
        call_data = create_call_res.json()
        assert call_data["id_call"] == call_id
        assert call_data["activity_id"] == activity_id
        assert call_data["call_status"] == "abierta"
        mock_call_service.return_value.create_call.assert_awaited_once()

        # 2.2 Postulación de alumno laborante (Rol Laborante)
        apply_res = client.post(
            f"/api/application-call/{call_id}/apply",
            json={"status": "aceptada"},
        )
        assert apply_res.status_code == status.HTTP_201_CREATED
        apply_data = apply_res.json()
        assert apply_data["id_application"] == 100
        assert apply_data["status"] == "aceptada"
        assert apply_data["staff_id"] == staff_id

        # Comprobación adicional por ruta canónica REST (/applications)
        apply_canonical_res = client.post(
            f"/api/application-call/{call_id}/applications",
            json={"status": "aceptada"},
        )
        assert apply_canonical_res.status_code == status.HTTP_201_CREATED

        # 2.3 Confirmación de selección de laborante (Rol Coordinador)
        confirm_res = client.post(
            f"/api/application-call/{call_id}/confirm-selection",
            json={"selected_ids": [100]},
        )
        assert confirm_res.status_code == status.HTTP_200_OK
        confirm_data = confirm_res.json()
        assert confirm_data["id_call"] == call_id
        assert confirm_data["call_status"] == "cerrada"
        assert confirm_data["counts"]["seleccionada"] == 1

        # Comprobación adicional por ruta canónica REST (PATCH /applications)
        confirm_canonical_res = client.patch(
            f"/api/application-call/{call_id}/applications",
            json={"selected_ids": [100]},
        )
        assert confirm_canonical_res.status_code == status.HTTP_200_OK

    # =========================================================================
    # Paso 3: Actividad y gestión de asistencia
    # =========================================================================
    with (
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_by_id",
            new_callable=AsyncMock,
        ) as mock_get_activity,
        patch(
            "app.modules.activities.repositories.attendance_repository.get_activity_staff_list",
            new_callable=AsyncMock,
        ) as mock_get_staff_list,
    ):
        mock_get_activity.return_value = activity
        mock_get_staff_list.return_value = [participation]

        # 3.1 Actualización atómica de asistencia por lote
        patch_attendance_res = client.patch(
            f"/api/activities/{activity_id}/attendance",
            json={"items": [{"id_staff": staff_id, "attended": True}]},
        )
        assert patch_attendance_res.status_code == status.HTTP_200_OK
        patch_att_data = patch_attendance_res.json()
        assert patch_att_data["updated_count"] == 1
        assert patch_att_data["items"][0]["id_staff"] == staff_id
        assert patch_att_data["items"][0]["attended"] is True
        assert patch_att_data["items"][0]["hours_worked"] == 3.0
        assert mock_db.commit.called

        # 3.2 Consulta de asistencia y cómputo consolidado de horas
        get_attendance_res = client.get(f"/api/activities/{activity_id}/attendance")
        assert get_attendance_res.status_code == status.HTTP_200_OK
        get_att_data = get_attendance_res.json()
        assert get_att_data["id_activity"] == activity_id
        assert get_att_data["activity_duration_hours"] == 3.0
        assert get_att_data["total_assigned"] == 1
        assert get_att_data["total_attended"] == 1
        assert len(get_att_data["items"]) == 1
        assert get_att_data["items"][0]["id_staff"] == staff_id
        assert get_att_data["items"][0]["attended"] is True
        assert get_att_data["items"][0]["hours_worked"] == 3.0

    # =========================================================================
    # Paso 4: Liquidación y reportería de pagos
    # =========================================================================
    with patch(
        "app.modules.activities.repositories.payment_report_repository.get_monthly_attended_staff",
        new=AsyncMock(return_value=[participation]),
    ):
        # 4.1 Consulta de previsualización consolidada de pagos
        preview_res = client.get("/api/reports/payments?month=11&year=2026")
        assert preview_res.status_code == status.HTTP_200_OK
        preview_data = preview_res.json()
        assert preview_data["month"] == 11
        assert preview_data["year"] == 2026
        assert preview_data["total_staff"] == 1
        assert preview_data["total_hours"] == 3.0
        assert preview_data["total_payment_clp"] == 30000
        assert preview_data["items"][0]["enrollment_number"] == "2021001"
        assert "Martín" in preview_data["items"][0]["staff_name"]
        assert preview_data["items"][0]["activities"][0]["activity_id"] == activity_id

        # 4.2 Exportación de nómina Excel en streaming con validación binaria
        export_res = client.get(
            "/api/reports/payments/export?month=11&year=2026&export_type=daily"
        )
        assert export_res.status_code == status.HTTP_200_OK
        assert (
            export_res.headers["content-type"]
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        assert (
            'attachment; filename="planilla_pagos_detalle_2026_11.xlsx"'
            in export_res.headers["content-disposition"]
        )

        # Validación determinista del formato binario XLSX
        file_bytes = io.BytesIO(export_res.content)
        assert zipfile.is_zipfile(file_bytes)

        workbook = openpyxl.load_workbook(file_bytes)
        worksheet = workbook.active
        assert worksheet is not None
        assert worksheet.max_row >= 2
