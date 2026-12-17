"""Pruebas unitarias para la lógica de negocio de ReportService en activities."""

import zipfile
from datetime import date, datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import openpyxl
import pytest
from fastapi import HTTPException, status

from app.auth.models.user_model import User
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.schemas.report_schema import (
    LaboranteKpiResponse,
    PaymentReportExportType,
)
from app.modules.activities.services.report_service import (
    PaymentReportService,
    ReportService,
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
    hourly_payment: int,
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
        activity_hourly_payment=hourly_payment,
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
        hourly_payment=35000,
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
        hourly_payment=20000,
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
        hourly_payment=40000,
        staff_id=2,
        enrollment_number="2021002",
        first_name="Carlos",
        last_name="Pérez",
        degree_name="Ingeniería Comercial",
    )

    with patch(
        "app.modules.activities.repositories.report_repository.get_monthly_attended_staff",
        new=AsyncMock(return_value=[p1, p2, p3]),
    ):
        report = await service.get_payment_report(month=9, year=2026)

        assert report.month == 9
        assert report.year == 2026
        assert report.total_staff == 2
        assert report.total_hours == 9.5
        assert report.total_payment_clp == 322500

        # Laborante Ana Rojas (5.5 hrs, $162.500)
        staff1 = next(s for s in report.items if s.enrollment_number == "2021001")
        assert staff1.staff_name == "Ana Rojas"
        assert staff1.total_activities == 2
        assert staff1.total_hours == 5.5
        assert staff1.total_payment_clp == 162500
        assert staff1.activities[0].activity_date == "21-sept"
        assert staff1.activities[0].activity_date_raw == date(2026, 9, 21)
        assert staff1.activities[0].hourly_payment_clp == 35000
        assert not hasattr(staff1, "staff_rut")

        # Laborante Carlos Pérez (4.0 hrs, $160.000)
        staff2 = next(s for s in report.items if s.enrollment_number == "2021002")
        assert staff2.total_hours == 4.0
        assert staff2.total_payment_clp == 160000


@pytest.mark.anyio
async def test_export_payment_report_excel_daily() -> None:
    """Verifica la exportación en modalidad DAILY sobre plantilla_pagos.xlsx con fechas nativas."""
    db = AsyncMock()
    service = PaymentReportService(db)

    p = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        hourly_payment=30000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )

    with patch(
        "app.modules.activities.repositories.report_repository.get_monthly_attended_staff",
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
        assert ws.cell(row=2, column=6).value == 30000
        assert ws.cell(row=2, column=7).value == 60000


@pytest.mark.anyio
async def test_export_payment_report_excel_sbl() -> None:
    """Verifica la exportación en modalidad SBL sobre plantilla_sbl.xlsx con parámetros no definidos en blanco."""
    db = AsyncMock()
    service = PaymentReportService(db)

    p = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        hourly_payment=45000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )

    with patch(
        "app.modules.activities.repositories.report_repository.get_monthly_attended_staff",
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
        assert ws.cell(row=2, column=4).value == 90000
        assert ws.cell(row=2, column=5).value == 9  # Mes de pago


@pytest.mark.anyio
async def test_get_my_kpis_success_with_comparison() -> None:
    """Verifica el cálculo de KPIs para un laborante con actividades en periodo actual y previo."""
    db = AsyncMock()
    service = ReportService(db)

    mock_staff = StudentStaff(
        id_staff=5,
        staff_id_user=10,
        staff_rut="12345678-9",
        staff_birth_date=date(2000, 1, 1),
        staff_enrollment_number="2021005",
        staff_status=StaffStatus.APPROVED,
        staff_id_degree=1,
    )

    # Actividades periodo actual (ej. Octubre 2026: 2 actividades, 4.5 hrs, $115000)
    act_curr_1 = Activity(
        id_activity="act-c1",
        activity_start_datetime=datetime(2026, 10, 5, 10, 0, tzinfo=SANTIAGO_TZ),
        activity_end_datetime=datetime(2026, 10, 5, 12, 30, tzinfo=SANTIAGO_TZ),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.FINISHED,
        activity_hourly_payment=30000,
        activity_id_coordinator=1,
    )
    act_curr_2 = Activity(
        id_activity="act-c2",
        activity_start_datetime=datetime(2026, 10, 15, 14, 0, tzinfo=SANTIAGO_TZ),
        activity_end_datetime=datetime(2026, 10, 15, 16, 0, tzinfo=SANTIAGO_TZ),
        activity_type=ActivityType.FAIR,
        activity_status=ActivityStatus.FINISHED,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )

    # Actividades periodo previo (Septiembre 2026: 1 actividad, 3.0 hrs, $90000)
    act_prev_1 = Activity(
        id_activity="act-p1",
        activity_start_datetime=datetime(2026, 9, 20, 9, 0, tzinfo=SANTIAGO_TZ),
        activity_end_datetime=datetime(2026, 9, 20, 12, 0, tzinfo=SANTIAGO_TZ),
        activity_type=ActivityType.PANEL,
        activity_status=ActivityStatus.FINISHED,
        activity_hourly_payment=30000,
        activity_id_coordinator=1,
    )

    with (
        patch(
            "app.modules.student_staff.repositories.student_staff_repository.get_staff_by_email",
            new=AsyncMock(return_value=mock_staff),
        ),
        patch(
            "app.modules.activities.repositories.report_repository.get_staff_attended_activities_in_range",
            side_effect=[[act_curr_1, act_curr_2], [act_prev_1]],
        ),
    ):
        fb_user = FirebaseUserSchema(
            uid="uid123", email="laborante@ufro.cl", name="Laborante Test"
        )
        res = await service.get_my_kpis(fb_user, month=10, year=2026)

        assert isinstance(res, LaboranteKpiResponse)
        assert res.month == 10
        assert res.year == 2026

        # Periodo actual
        assert res.current.activities_attended == 2
        assert res.current.total_hours == 4.5
        assert res.current.total_payment_clp == 115000

        # Periodo previo
        assert res.previous.activities_attended == 1
        assert res.previous.total_hours == 3.0
        assert res.previous.total_payment_clp == 90000


@pytest.mark.anyio
async def test_get_my_kpis_january_transition() -> None:
    """Verifica que para enero se consulten correctamente los KPIs de diciembre del año anterior."""
    db = AsyncMock()
    service = ReportService(db)

    mock_staff = StudentStaff(
        id_staff=5,
        staff_id_user=10,
        staff_rut="12345678-9",
        staff_birth_date=date(2000, 1, 1),
        staff_enrollment_number="2021005",
        staff_status=StaffStatus.APPROVED,
        staff_id_degree=1,
    )

    mock_get_activities = AsyncMock(return_value=[])

    with (
        patch(
            "app.modules.student_staff.repositories.student_staff_repository.get_staff_by_email",
            new=AsyncMock(return_value=mock_staff),
        ),
        patch(
            "app.modules.activities.repositories.report_repository.get_staff_attended_activities_in_range",
            new=mock_get_activities,
        ),
    ):
        fb_user = FirebaseUserSchema(
            uid="uid123", email="laborante@ufro.cl", name="Laborante Test"
        )
        res = await service.get_my_kpis(fb_user, month=1, year=2026)

        assert res.month == 1
        assert res.year == 2026

        # Comprobar llamadas al repositorio: primera para ene 2026, segunda para dic 2025
        assert mock_get_activities.await_count == 2
        calls = mock_get_activities.await_args_list

        # Primera llamada: mes 1 año 2026
        call_current_start = calls[0].args[2]
        assert call_current_start.month == 1
        assert call_current_start.year == 2026

        # Segunda llamada: mes 12 año 2025
        call_prev_start = calls[1].args[2]
        assert call_prev_start.month == 12
        assert call_prev_start.year == 2025


@pytest.mark.anyio
async def test_get_my_kpis_zero_activities() -> None:
    """Verifica que un laborante sin actividades retorne ceros en todas las métricas."""
    db = AsyncMock()
    service = ReportService(db)

    mock_staff = StudentStaff(
        id_staff=8,
        staff_id_user=12,
        staff_rut="11223344-5",
        staff_birth_date=date(2001, 5, 5),
        staff_enrollment_number="2021008",
        staff_status=StaffStatus.APPROVED,
        staff_id_degree=1,
    )

    with (
        patch(
            "app.modules.student_staff.repositories.student_staff_repository.get_staff_by_email",
            new=AsyncMock(return_value=mock_staff),
        ),
        patch(
            "app.modules.activities.repositories.report_repository.get_staff_attended_activities_in_range",
            new=AsyncMock(return_value=[]),
        ),
    ):
        res = await service.get_my_kpis("laborante@ufro.cl", month=5, year=2026)

        assert res.current.activities_attended == 0
        assert res.current.total_hours == 0.0
        assert res.current.total_payment_clp == 0

        assert res.previous.activities_attended == 0
        assert res.previous.total_hours == 0.0
        assert res.previous.total_payment_clp == 0


@pytest.mark.anyio
async def test_get_my_kpis_non_existent_or_unapproved_staff() -> None:
    """Verifica que usuarios sin perfil de laborante o no aprobados sean rechazados con HTTP 403."""
    db = AsyncMock()
    service = ReportService(db)

    # Caso 1: Laborante no existe en tabla student_staff
    with patch(
        "app.modules.student_staff.repositories.student_staff_repository.get_staff_by_email",
        new=AsyncMock(return_value=None),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await service.get_my_kpis("inexistente@ufro.cl", month=5, year=2026)
        assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN

    # Caso 2: Laborante existe pero con estado pendiente
    pending_staff = StudentStaff(
        id_staff=9,
        staff_id_user=13,
        staff_rut="99887766-5",
        staff_birth_date=date(2001, 1, 1),
        staff_enrollment_number="2021009",
        staff_status=StaffStatus.PENDING,
        staff_id_degree=1,
    )
    with patch(
        "app.modules.student_staff.repositories.student_staff_repository.get_staff_by_email",
        new=AsyncMock(return_value=pending_staff),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await service.get_my_kpis("pendiente@ufro.cl", month=5, year=2026)
        assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN


def test_compute_activity_payment() -> None:
    """Valida la regla de cálculo de honorarios con horas exactas y redondeo half-up."""
    # 1. 2 h * $30.000 = 60000
    act1 = Activity(
        activity_start_datetime=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        activity_end_datetime=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        activity_hourly_payment=30000,
    )
    assert ReportService._compute_activity_payment(act1) == 60000

    # 2. 1 h 20 min (80 min) * $30.000 = 40000 (horas exactas)
    act2 = Activity(
        activity_start_datetime=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        activity_end_datetime=datetime(2026, 9, 21, 11, 20, tzinfo=SANTIAGO_TZ),
        activity_hourly_payment=30000,
    )
    assert ReportService._compute_activity_payment(act2) == 40000

    # 3. activity_hourly_payment=None -> 0
    act3 = Activity(
        activity_start_datetime=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        activity_end_datetime=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        activity_hourly_payment=None,
    )
    assert ReportService._compute_activity_payment(act3) == 0

    # 4. Redondeo half-up: 30 min * $30.001 = 15000.5 -> 15001
    act4 = Activity(
        activity_start_datetime=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        activity_end_datetime=datetime(2026, 9, 21, 10, 30, tzinfo=SANTIAGO_TZ),
        activity_hourly_payment=30001,
    )
    assert ReportService._compute_activity_payment(act4) == 15001

    # 5. Duración menor o igual a cero -> 0
    act5 = Activity(
        activity_start_datetime=datetime(2026, 9, 21, 12, 0, tzinfo=SANTIAGO_TZ),
        activity_end_datetime=datetime(2026, 9, 21, 10, 0, tzinfo=SANTIAGO_TZ),
        activity_hourly_payment=30000,
    )
    assert ReportService._compute_activity_payment(act5) == 0


@pytest.mark.anyio
async def test_get_payment_report_custom_date_range() -> None:
    """Verifica la generación de reporte con rango de fechas personalizado (ej. 21-ago al 20-sep)."""
    db = AsyncMock()
    service = PaymentReportService(db)

    p1 = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 8, 25, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 8, 25, 12, 0, tzinfo=SANTIAGO_TZ),
        hourly_payment=30000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )

    mock_repo = AsyncMock(return_value=[p1])
    with patch(
        "app.modules.activities.repositories.report_repository.get_monthly_attended_staff",
        new=mock_repo,
    ):
        report = await service.get_payment_report(
            month=9,
            year=2026,
            start_date=date(2026, 8, 21),
            end_date=date(2026, 9, 20),
        )

        assert report.month == 9
        assert report.year == 2026
        assert report.start_date == date(2026, 8, 21)
        assert report.end_date == date(2026, 9, 20)
        assert report.total_staff == 1
        assert report.total_hours == 2.0
        assert report.total_payment_clp == 60000

        # Verifica los límites exactos pasados al repositorio
        mock_repo.assert_awaited_once_with(
            db,
            datetime(2026, 8, 21, 0, 0, 0, tzinfo=SANTIAGO_TZ),
            datetime(2026, 9, 20, 23, 59, 59, 999999, tzinfo=SANTIAGO_TZ),
        )


@pytest.mark.anyio
async def test_get_payment_report_date_range_validation_errors() -> None:
    """Verifica que combinaciones inválidas de fechas en get_payment_report lancen HTTP 400."""
    db = AsyncMock()
    service = PaymentReportService(db)

    # Solo start_date
    with pytest.raises(HTTPException) as exc_single_start:
        await service.get_payment_report(
            month=9, year=2026, start_date=date(2026, 8, 21), end_date=None
        )
    assert exc_single_start.value.status_code == status.HTTP_400_BAD_REQUEST
    assert "Debe proporcionar ambos" in exc_single_start.value.detail

    # Solo end_date
    with pytest.raises(HTTPException) as exc_single_end:
        await service.get_payment_report(
            month=9, year=2026, start_date=None, end_date=date(2026, 9, 20)
        )
    assert exc_single_end.value.status_code == status.HTTP_400_BAD_REQUEST
    assert "Debe proporcionar ambos" in exc_single_end.value.detail

    # start_date posterior a end_date
    with pytest.raises(HTTPException) as exc_inverted:
        await service.get_payment_report(
            month=9,
            year=2026,
            start_date=date(2026, 9, 25),
            end_date=date(2026, 9, 20),
        )
    assert exc_inverted.value.status_code == status.HTTP_400_BAD_REQUEST
    assert "no puede ser posterior" in exc_inverted.value.detail


@pytest.mark.anyio
async def test_export_payment_report_excel_custom_date_range() -> None:
    """Verifica la exportación en Excel con parámetros de rango de fecha personalizados."""
    db = AsyncMock()
    service = PaymentReportService(db)

    p = _create_mock_participation(
        activity_id="act-1",
        start_dt=datetime(2026, 8, 25, 10, 0, tzinfo=SANTIAGO_TZ),
        end_dt=datetime(2026, 8, 25, 12, 0, tzinfo=SANTIAGO_TZ),
        hourly_payment=30000,
        staff_id=1,
        enrollment_number="2021001",
        first_name="Ana",
        last_name="Rojas",
        degree_name="Ingeniería Civil Informática",
    )

    mock_repo = AsyncMock(return_value=[p])
    with patch(
        "app.modules.activities.repositories.report_repository.get_monthly_attended_staff",
        new=mock_repo,
    ):
        buffer, filename = await service.export_payment_report_excel(
            month=9,
            year=2026,
            export_type=PaymentReportExportType.DAILY,
            start_date=date(2026, 8, 21),
            end_date=date(2026, 9, 20),
        )
        assert filename == "planilla_pagos_detalle_2026_09.xlsx"
        assert zipfile.is_zipfile(buffer)
        mock_repo.assert_awaited_once_with(
            db,
            datetime(2026, 8, 21, 0, 0, 0, tzinfo=SANTIAGO_TZ),
            datetime(2026, 9, 20, 23, 59, 59, 999999, tzinfo=SANTIAGO_TZ),
        )
