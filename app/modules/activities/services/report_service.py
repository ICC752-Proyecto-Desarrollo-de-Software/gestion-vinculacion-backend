"""Servicio de negocio para la consolidación, previsualización, exportación de reportes y KPIs."""

import asyncio
import io
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import Activity
from app.modules.activities.repositories import report_repository
from app.modules.activities.schemas.report_schema import (
    LaboranteKpiItem,
    LaboranteKpiResponse,
    PaymentReportExportType,
    PaymentReportPreviewResponse,
    StaffActivityReportItem,
    StaffPaymentSummaryItem,
)
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.modules.student_staff.repositories import student_staff_repository
from app.shared.document_generation.excel_service import (
    TEMPLATES_DIR,
    ExcelGenerator,
    format_short_date,
)
from app.shared.time_utils import (
    SANTIAGO_TZ,
    compute_month_bounds,
    get_previous_month,
    resolve_report_period_bounds,
)


class ReportService:
    """Orquesta la consolidación mensual de asistencias, honorarios y KPIs de laborantes."""

    def __init__(self, db: AsyncSession) -> None:
        self.session = db

    @staticmethod
    def _validate_period(month: int, year: int) -> None:
        """Valida que los parámetros de periodo sean coherentes."""
        if month < 1 or month > 12:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Mes inválido ({month}). Debe estar comprendido entre 1 y 12.",
            )
        if year < 2020 or year > 2100:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Año inválido ({year}). Debe estar comprendido entre 2020 y 2100.",
            )

    @staticmethod
    def _compute_period_bounds(month: int, year: int) -> tuple[datetime, datetime]:
        """Calcula las marcas temporales de inicio y fin de mes en zona horaria de Santiago."""
        return compute_month_bounds(month, year)

    @staticmethod
    def _compute_activity_hours(activity: Activity) -> float:
        """Calcula la duración en horas de una actividad redondeada a dos decimales."""
        seconds = (
            activity.activity_end_datetime - activity.activity_start_datetime
        ).total_seconds()
        return round(max(seconds, 0.0) / 3600.0, 2)

    @staticmethod
    def _compute_activity_payment(activity: Activity) -> int:
        """Calcula los honorarios devengados en CLP por una actividad asistida."""
        hourly_rate = activity.activity_hourly_payment
        if not hourly_rate:
            return 0
        seconds = (
            activity.activity_end_datetime - activity.activity_start_datetime
        ).total_seconds()
        if seconds <= 0:
            return 0
        exact_hours = Decimal(str(seconds)) / Decimal(3600)
        total = Decimal(str(hourly_rate)) * exact_hours
        return int(total.quantize(Decimal(1), rounding=ROUND_HALF_UP))

    async def _get_approved_laborante_staff(
        self, firebase_user: FirebaseUserSchema | str
    ) -> StudentStaff:
        """Obtiene y valida el perfil de laborante activo y aprobado para el usuario."""
        email = (
            firebase_user.email
            if isinstance(firebase_user, FirebaseUserSchema)
            else firebase_user
        )
        staff = await student_staff_repository.get_staff_by_email(self.session, email)
        if not staff or staff.staff_status != StaffStatus.APPROVED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Acceso denegado: El usuario no cuenta con un perfil de laborante aprobado.",
            )
        return staff

    def _build_kpi_aggregate(self, activities: list[Activity]) -> LaboranteKpiItem:
        """Agrega horas y honorarios acumulados para una colección de actividades asistidas."""
        total_hours = round(
            sum(self._compute_activity_hours(act) for act in activities), 2
        )
        total_payment = sum(self._compute_activity_payment(act) for act in activities)
        return LaboranteKpiItem(
            activities_attended=len(activities),
            total_hours=total_hours,
            total_payment_clp=total_payment,
        )

    async def get_my_kpis(
        self,
        firebase_user: FirebaseUserSchema | str,
        month: int | None = None,
        year: int | None = None,
    ) -> LaboranteKpiResponse:
        """Calcula los indicadores clave de desempeño (KPIs) personales del laborante autenticado."""
        now_santiago = datetime.now(SANTIAGO_TZ)
        resolved_month = now_santiago.month if month is None else month
        resolved_year = now_santiago.year if year is None else year
        self._validate_period(resolved_month, resolved_year)

        staff = await self._get_approved_laborante_staff(firebase_user)

        curr_start, curr_end = compute_month_bounds(resolved_month, resolved_year)
        prev_month, prev_year = get_previous_month(resolved_month, resolved_year)
        prev_start, prev_end = compute_month_bounds(prev_month, prev_year)

        curr_acts = await report_repository.get_staff_attended_activities_in_range(
            self.session, staff.id_staff, curr_start, curr_end
        )
        prev_acts = await report_repository.get_staff_attended_activities_in_range(
            self.session, staff.id_staff, prev_start, prev_end
        )

        return LaboranteKpiResponse(
            month=resolved_month,
            year=resolved_year,
            current=self._build_kpi_aggregate(curr_acts),
            previous=self._build_kpi_aggregate(prev_acts),
        )

    def _group_participations_by_staff(
        self, participations: list[Any]
    ) -> dict[int, dict[str, Any]]:
        """Agrupa las participaciones asistidas por laborante estructurando el detalle de actividades."""
        grouped_staff: dict[int, dict[str, Any]] = {}
        for rec in participations:
            staff = rec.student_staff
            user = staff.user if staff else None
            activity = rec.activity
            if not staff or not user or not activity:
                continue

            staff_id = staff.id_staff
            if staff_id not in grouped_staff:
                degree_name = (
                    staff.degree.degree_name if staff.degree else "Sin carrera"
                )
                grouped_staff[staff_id] = {
                    "id_staff": staff_id,
                    "enrollment_number": staff.staff_enrollment_number,
                    "staff_name": f"{user.user_name} {user.user_lastname}".strip(),
                    "degree_name": degree_name,
                    "activities": [],
                }

            act_type = getattr(
                activity.activity_type, "value", str(activity.activity_type)
            )
            grouped_staff[staff_id]["activities"].append(
                StaffActivityReportItem(
                    activity_id=activity.id_activity,
                    activity_date=format_short_date(activity.activity_start_datetime),
                    activity_date_raw=activity.activity_start_datetime.astimezone(
                        SANTIAGO_TZ
                    ).date(),
                    activity_type=act_type,
                    duration_hours=self._compute_activity_hours(activity),
                    hourly_payment_clp=activity.activity_hourly_payment or 0,
                    payment_clp=self._compute_activity_payment(activity),
                )
            )
        return grouped_staff

    @staticmethod
    def _build_staff_summary_items(
        grouped_staff: dict[int, dict[str, Any]],
    ) -> list[StaffPaymentSummaryItem]:
        """Construye y ordena la lista agregada de resúmenes de pago por laborante."""
        summary_items: list[StaffPaymentSummaryItem] = []
        for staff_info in grouped_staff.values():
            activities = staff_info["activities"]
            tot_hours = round(sum(a.duration_hours for a in activities), 2)
            tot_payment = sum(a.payment_clp for a in activities)
            summary_items.append(
                StaffPaymentSummaryItem(
                    id_staff=staff_info["id_staff"],
                    enrollment_number=staff_info["enrollment_number"],
                    staff_name=staff_info["staff_name"],
                    degree_name=staff_info["degree_name"],
                    total_activities=len(activities),
                    total_hours=tot_hours,
                    total_payment_clp=tot_payment,
                    activities=activities,
                )
            )
        summary_items.sort(key=lambda s: s.staff_name)
        return summary_items

    async def get_payment_report(
        self,
        month: int,
        year: int,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> PaymentReportPreviewResponse:
        """Genera el reporte consolidado mensual de pagos para previsualización JSON."""
        self._validate_period(month, year)
        try:
            start_dt, end_dt, eff_start_date, eff_end_date = (
                resolve_report_period_bounds(
                    month=month,
                    year=year,
                    start_date=start_date,
                    end_date=end_date,
                )
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        participations = await report_repository.get_monthly_attended_staff(
            self.session, start_dt, end_dt
        )
        grouped_staff = self._group_participations_by_staff(participations)
        summary_items = self._build_staff_summary_items(grouped_staff)

        total_global_hours = round(sum(s.total_hours for s in summary_items), 2)
        total_global_payment = sum(s.total_payment_clp for s in summary_items)

        return PaymentReportPreviewResponse(
            month=month,
            year=year,
            start_date=eff_start_date,
            end_date=eff_end_date,
            total_staff=len(summary_items),
            total_hours=total_global_hours,
            total_payment_clp=total_global_payment,
            items=summary_items,
        )

    @staticmethod
    def _build_export_rows(
        report: PaymentReportPreviewResponse,
        export_type: PaymentReportExportType,
        month: int,
        year: int,
    ) -> tuple[Path, list[str], list[list[Any]], str]:
        """Prepara la plantilla, encabezados, filas de datos y nombre de archivo para exportación."""
        if export_type == PaymentReportExportType.SBL:
            template_path = TEMPLATES_DIR / "plantilla_sbl.xlsx"
            headers = ["MATRICULA", "COMETIDO", "C.C", "MONTO", "Nº MES PAGO"]
            rows = [
                [item.enrollment_number, "", "", item.total_payment_clp, month]
                for item in report.items
            ]
            filename = f"planilla_sbl_consolidada_{year}_{month:02d}.xlsx"
        else:
            template_path = TEMPLATES_DIR / "plantilla_pagos.xlsx"
            headers = [
                "Fecha",
                "NOMBRE",
                "NUMERO DE MATRICULA",
                "Actividad",
                "Horas Trabajadas",
                "Valor Por hora",
                "Total",
            ]
            rows = [
                [
                    act.activity_date_raw,
                    item.staff_name,
                    item.enrollment_number,
                    act.activity_type.capitalize(),
                    act.duration_hours,
                    act.hourly_payment_clp,
                    act.payment_clp,
                ]
                for item in report.items
                for act in item.activities
            ]
            filename = f"planilla_pagos_detalle_{year}_{month:02d}.xlsx"

        return template_path, headers, rows, filename

    async def export_payment_report_excel(
        self,
        month: int,
        year: int,
        export_type: PaymentReportExportType = PaymentReportExportType.DAILY,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> tuple[io.BytesIO, str]:
        """Exporta la planilla mensual de pagos en formato XLSX en memoria para streaming."""
        report = await self.get_payment_report(
            month=month,
            year=year,
            start_date=start_date,
            end_date=end_date,
        )
        template_path, headers, rows, filename = self._build_export_rows(
            report, export_type, month, year
        )

        if template_path.exists():
            buffer = await asyncio.to_thread(
                ExcelGenerator.generate_from_template,
                template_path=template_path,
                rows=rows,
                start_row=2,
            )
        else:
            sheet_title = f"{export_type.value.upper()}_{year}_{month:02d}"
            buffer = await asyncio.to_thread(
                ExcelGenerator.generate_tabular_sheet,
                headers=headers,
                rows=rows,
                sheet_title=sheet_title,
            )

        return buffer, filename


# Alias para compatibilidad con código existente
PaymentReportService = ReportService
