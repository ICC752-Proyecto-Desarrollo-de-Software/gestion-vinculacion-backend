"""Pruebas unitarias para la lógica de negocio de PaymentReportService en activities."""

import zipfile
from datetime import date, datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import openpyxl
import pytest
from fastapi import HTTPException, status

from app.auth.models.user_model import User
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.schemas.payment_report_schema import (
    PaymentReportExportType,
)
from app.modules.activities.services.payment_report_service import (
    PaymentReportService,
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


def test_validate_period_errors() -> None:
    """Valida que meses o años fuera de rango lancen HTTP 400 Bad Request."""
    db = AsyncMock()
    service = PaymentReportService(db)

    with pytest.raises(HTTPException) as exc_month_low:
        service._validate_period(month=0, year=2026)
    assert exc_month_low.value.status_code == status.HTTP_400_BAD_REQUEST

    with pytest.raises(HTTPException) as exc_month_high:
        service._validate_period(month=13, year=2026)
    assert exc_month_high.value.status_code == status.HTTP_400_BAD_REQUEST

    with pytest.raises(HTTPException) as exc_year_low:
        service._validate_period(month=9, year=2019)
    assert exc_year_low.value.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.anyio
async def test_get_payment_report_aggregation() -> None:
    """Verifica el cálculo de horas, tarifas y consolidación por laborante."""
    db = AsyncMock()
    service = PaymentReportService(db)

    p1 = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 21, 13, 30, tzinfo=SANTIAGO_TZ),
        payment=35000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )
    p2 = _create_mock_participation(
        activity_id="act-2",
        start_dt=datetime(2026, 9, 25, 14, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 25, 16, 0, tzinfo=SANTIAGO_TZ),
        payment=20000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )
    p3 = _create_mock_participation(
        activity_id="act-3",
        start_dt=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 21, 14, 0, tzinfo=SANTIAGO_TZ),
        payment=40000,
        staff_id=2,
        enrollment_number="2021002",
        first_name="Carlos",
        last_name="Pérez",
        degree_name="Ingeniería Comercial",
    )

    with patch(
        "app.modules.activities.repositories.payment_report_repository.get_monthly_attended_staff",
        new=AsyncMock(return_value=[p1, p2, p3]),
    ):
        report = await service.get_payment_report(month=9, year=2026)

        assert report.month == 9
        assert report.year == 2026
        assert report.total_staff == 2
        assert report.total_hours == 9.5
        assert report.total_payment_clp == 95000

        # Laborante Ana Rojas (5.5 hrs, $55.000)
        staff1 = next(s for s in report.items if s.enrollment_number == "2021001")
        assert staff1.staff_name == "Ana Rojas"
        assert staff1.total_activities == 2
        assert staff1.total_hours == 5.5
        assert staff1.total_payment_clp == 55000
        assert staff1.activities[0].activity_date == "21-sept"
        assert staff1.activities[0].activity_date_raw == date(2026, 9, 21)
        assert not hasattr(staff1, "staff_rut")

        # Laborante Carlos Pérez (4.0 hrs, $40.000)
        staff2 = next(s for s in report.items if s.enrollment_number == "2021002")
        assert staff2.total_hours == 4.0
        assert staff2.total_payment_clp == 40000


@pytest.mark.anyio
async def test_export_payment_report_excel_daily() -> None:
    """Verifica la exportación en modalidad DAILY sobre plantilla_pagos.xlsx con fechas nativas."""
    db = AsyncMock()
    service = PaymentReportService(db)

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
        buffer, filename = await service.export_payment_report_excel(
            month=9, year=2026, export_type=PaymentReportExportType.DAILY
        )
        assert filename == "planilla_pagos_detalle_2026_09.xlsx"
        assert zipfile.is_zipfile(buffer)

        buffer.seek(0)
        wb = openpyxl.load_workbook(buffer)
        ws = wb.active

        assert ws.cell(row=1, column=1).value == "Fecha"
        assert ws.cell(row=1, column=2).value == "NOMBRE"
        assert ws.cell(row=1, column=3).value == "NUMERO DE MATRICULA"
        assert ws.cell(row=1, column=4).value == "Actividad"
        assert ws.cell(row=1, column=5).value == "Horas Trabajadas"
        assert ws.cell(row=1, column=6).value == "Valor Por hora"
        assert ws.cell(row=1, column=7).value == "Total"

        # Fecha nativa en fila 2
        cell_date = ws.cell(row=2, column=1)
        assert isinstance(cell_date.value, (date, datetime))
        assert cell_date.number_format == "d-mmm"
        assert ws.cell(row=2, column=2).value == "Ana Rojas"
        assert ws.cell(row=2, column=3).value == "2021001"
        assert ws.cell(row=2, column=5).value == 2.0
        assert ws.cell(row=2, column=6).value == 15000.0
        assert ws.cell(row=2, column=7).value == 30000


@pytest.mark.anyio
async def test_export_payment_report_excel_sbl() -> None:
    """Verifica la exportación en modalidad SBL sobre plantilla_sbl.xlsx con parámetros no definidos en blanco."""
    db = AsyncMock()
    service = PaymentReportService(db)

    p = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        payment=45000,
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
        buffer, filename = await service.export_payment_report_excel(
            month=9, year=2026, export_type=PaymentReportExportType.SBL
        )
        assert filename == "planilla_sbl_consolidada_2026_09.xlsx"
        assert zipfile.is_zipfile(buffer)

        buffer.seek(0)
        wb = openpyxl.load_workbook(buffer)
        ws = wb.active

        assert ws.cell(row=1, column=1).value == "MATRICULA"
        assert ws.cell(row=1, column=2).value == "COMETIDO"
        assert ws.cell(row=1, column=3).value == "C.C"
        assert ws.cell(row=1, column=4).value == "MONTO"
        assert ws.cell(row=1, column=5).value == "Nº MES PAGO"

        # Fila 2 de datos
        assert ws.cell(row=2, column=1).value == "2021001"
        # COMETIDO y C.C en blanco según directiva
        assert ws.cell(row=2, column=2).value in ("", None)
        assert ws.cell(row=2, column=3).value in ("", None)
        assert ws.cell(row=2, column=4).value == 45000
        assert ws.cell(row=2, column=5).value == 9  # Mes de pago
