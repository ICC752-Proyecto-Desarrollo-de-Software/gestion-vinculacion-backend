"""Pruebas de integración HTTP para los endpoints de reports (/api/reports) dentro de activities."""

import io
import zipfile
from collections.abc import Generator
from datetime import date, datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import openpyxl
import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import coordinator_guard
from app.auth.models.user_model import User
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.main import app
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.application_call.models.activity_staff_model import (
    ActivityStaff,
)
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)

SANTIAGO_TZ = ZoneInfo("America/Santiago")


@pytest.fixture
def coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-test-123",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )


@pytest.fixture
def mock_db() -> AsyncMock:
    """Genera mock de sesión asíncrona de base de datos."""
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    return session


@pytest.fixture
def client(
    coordinator_user: FirebaseUserSchema, mock_db: AsyncMock
) -> Generator[TestClient]:
    """Cliente de pruebas con inyección de guard de coordinador y sesión mock."""
    app.dependency_overrides[coordinator_guard] = lambda: coordinator_user
    app.dependency_overrides[get_db] = lambda: mock_db
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


def _create_mock_participation(
    activity_id: str,
    start_dt: datetime,
    end_dt: datetime,
    payment: int,
    staff_id: int,
    enrollment_number: str,
    first_name: str,
    last_name: str,
    degree_name: str,
) -> ActivityStaff:
    """Construye una entidad ActivityStaff simulada con relaciones populadas."""
    user = User(
        id_user=staff_id,
        user_name=first_name,
        user_lastname=last_name,
        user_email=f"{first_name.lower()}@ufromail.cl",
        user_id_role=2,
    )
    degree = Degree(
        id_degree=1,
        degree_name=degree_name,
        degree_id_faculty=1,
    )
    staff = StudentStaff(
        id_staff=staff_id,
        staff_id_user=staff_id,
        staff_rut="12345678-9",
        staff_birth_date=date(2000, 1, 1),
        staff_enrollment_number=enrollment_number,
        staff_status=StaffStatus.APPROVED,
        staff_id_degree=1,
    )
    staff.user = user
    staff.degree = degree

    activity = Activity(
        id_activity=activity_id,
        activity_start_datetime=start_dt,
        activity_end_datetime=end_dt,
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.FINISHED,
        activity_payment=payment,
        activity_id_coordinator=1,
    )

    rec = ActivityStaff(
        id_activity_staff=100 + staff_id,
        act_staff_id_activity=activity_id,
        act_staff_id_staff=staff_id,
        act_staff_attended=True,
        act_staff_assigned_at=start_dt,
        act_staff_attendance_at=start_dt,
    )
    rec.activity = activity
    rec.student_staff = staff
    return rec


def test_reports_status(client: TestClient) -> None:
    """Verifica la operatividad del endpoint /status."""
    res = client.get("/api/reports/status")
    assert res.status_code == status.HTTP_200_OK
    assert res.json() == {
        "status": "ok",
        "message": "El módulo reports está operativo.",
    }


def test_reports_unauthorized_access() -> None:
    """Verifica rechazo 401 si no hay credenciales de autenticación."""
    app.dependency_overrides.clear()
    unauth_client = TestClient(app)

    res = unauth_client.get("/api/reports/payments?month=9&year=2026")
    assert res.status_code == status.HTTP_401_UNAUTHORIZED


def test_preview_payment_report_endpoint(client: TestClient) -> None:
    """Verifica respuesta JSON 200 en GET /api/reports/payments."""
    p = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        payment=30000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )

    with patch(
        "app.modules.activities.repositories.payment_report_repository.get_monthly_attended_staff",
        new=AsyncMock(return_value=[p]),
    ):
        res = client.get("/api/reports/payments?month=9&year=2026")
        assert res.status_code == status.HTTP_200_OK
        data = res.json()
        assert data["month"] == 9
        assert data["year"] == 2026
        assert data["total_staff"] == 1
        assert data["total_hours"] == 2.0
        assert data["total_payment_clp"] == 30000
        assert data["items"][0]["enrollment_number"] == "2021001"
        assert data["items"][0]["activities"][0]["activity_date"] == "21-sept"


def test_export_payment_report_daily_endpoint(client: TestClient) -> None:
    """Verifica descarga streaming XLSX en modalidad DAILY."""
    p = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        payment=30000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )

    with patch(
        "app.modules.activities.repositories.payment_report_repository.get_monthly_attended_staff",
        new=AsyncMock(return_value=[p]),
    ):
        res = client.get(
            "/api/reports/payments/export?month=9&year=2026&export_type=daily"
        )
        assert res.status_code == status.HTTP_200_OK
        assert (
            res.headers["content-type"]
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        assert (
            'attachment; filename="planilla_pagos_detalle_2026_09.xlsx"'
            in res.headers["content-disposition"]
        )

        file_bytes = io.BytesIO(res.content)
        assert zipfile.is_zipfile(file_bytes)
        wb = openpyxl.load_workbook(file_bytes)
        ws = wb.active
        assert ws.cell(row=1, column=1).value == "Fecha"
        assert ws.cell(row=2, column=2).value == "Ana Rojas"


def test_export_payment_report_sbl_endpoint(client: TestClient) -> None:
    """Verifica descarga streaming XLSX en modalidad SBL."""
    p = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        payment=50000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )

    with patch(
        "app.modules.activities.repositories.payment_report_repository.get_monthly_attended_staff",
        new=AsyncMock(return_value=[p]),
    ):
        res = client.get(
            "/api/reports/payments/export?month=9&year=2026&export_type=sbl"
        )
        assert res.status_code == status.HTTP_200_OK
        assert (
            'attachment; filename="planilla_sbl_consolidada_2026_09.xlsx"'
            in res.headers["content-disposition"]
        )

        file_bytes = io.BytesIO(res.content)
        assert zipfile.is_zipfile(file_bytes)
        wb = openpyxl.load_workbook(file_bytes)
        ws = wb.active
        assert ws.cell(row=1, column=1).value == "MATRICULA"
        assert ws.cell(row=2, column=1).value == "2021001"
        assert ws.cell(row=2, column=2).value in ("", None)
        assert ws.cell(row=2, column=3).value in ("", None)
        assert ws.cell(row=2, column=4).value == 50000
        assert ws.cell(row=2, column=5).value == 9


def test_payment_report_endpoint_validation_error(client: TestClient) -> None:
    """Comprueba que mes o año inválido devuelvan HTTP 400 Bad Request."""
    res = client.get("/api/reports/payments?month=15&year=2026")
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert "Mes inválido" in res.json()["detail"]
