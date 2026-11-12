"""Servicio de negocio para la consolidación, previsualización y exportación de reportes de pago."""

import calendar
import io
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.activities.models.activity_model import Activity
from app.modules.activities.repositories import report_repository
from app.modules.activities.schemas.report_schema import (
    PaymentReportExportType,
    PaymentReportPreviewResponse,
    StaffActivityReportItem,
    StaffPaymentSummaryItem,
)
from app.shared.document_generation.excel_service import (
    TEMPLATES_DIR,
    ExcelGenerator,
    format_short_date,
)

SANTIAGO_TZ = ZoneInfo("America/Santiago")


class ReportService:
    """Orquesta la consolidación mensual de asistencias y honorarios de laborantes."""

    def __init__(self, db: AsyncSession) -> None:
        """Inicializa el servicio con la sesión activa de base de datos.

        Args:
            db (AsyncSession): Sesión asíncrona de base de datos.
        """
        self.session = db

    @staticmethod
    def _validate_period(month: int, year: int) -> None:
        """Valida que los parámetros de periodo sean coherentes.

        Args:
            month (int): Mes a consultar (1-12).
            year (int): Año a consultar (>= 2020).

        Raises:
            HTTPException: 400 si el mes o año están fuera de rango.
        """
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
        """Calcula las marcas temporales de inicio y fin de mes en zona horaria de Santiago.

        Args:
            month (int): Mes del periodo.
            year (int): Año del periodo.

        Returns:
            tuple[datetime, datetime]: Inicio (00:00:00) y fin (23:59:59.999999) del mes.
        """
        _, last_day = calendar.monthrange(year, month)
        start_dt = datetime(year, month, 1, 0, 0, 0, tzinfo=SANTIAGO_TZ)
        end_dt = datetime(year, month, last_day, 23, 59, 59, 999999, tzinfo=SANTIAGO_TZ)
        return start_dt, end_dt

    @staticmethod
    def _compute_activity_hours(activity: Activity) -> float:
        """Calcula la duración en horas de una actividad redondeada a dos decimales.

        Args:
            activity (Activity): Entidad con marcas de inicio y término.

        Returns:
            float: Duración calculada en horas.
        """
        seconds = (
            activity.activity_end_datetime - activity.activity_start_datetime
        ).total_seconds()
        return round(max(seconds, 0.0) / 3600.0, 2)

    async def get_payment_report(
        self, month: int, year: int
    ) -> PaymentReportPreviewResponse:
        """Genera el reporte consolidado mensual de pagos para previsualización JSON.

        Args:
            month (int): Mes del reporte (1-12).
            year (int): Año del reporte.

        Returns:
            PaymentReportPreviewResponse: Estructura agregada por laborante.
        """
        self._validate_period(month, year)
        start_dt, end_dt = self._compute_period_bounds(month, year)

        participations = await report_repository.get_monthly_attended_staff(
            self.session, start_dt, end_dt
        )

        grouped_staff: dict[int, dict] = {}
        for rec in participations:
            staff = rec.student_staff
            user = staff.user if staff else None
            activity = rec.activity

            if not staff or not user or not activity:
                continue

            staff_id = staff.id_staff
            if staff_id not in grouped_staff:
                full_name = f"{user.user_name} {user.user_lastname}".strip()
                degree_name = (
                    staff.degree.degree_name if staff.degree else "Sin carrera"
                )
                grouped_staff[staff_id] = {
                    "id_staff": staff_id,
                    "enrollment_number": staff.staff_enrollment_number,
                    "staff_name": full_name,
                    "degree_name": degree_name,
                    "activities": [],
                }

            hours = self._compute_activity_hours(activity)
            payment = activity.activity_payment or 0
            formatted_date = format_short_date(activity.activity_start_datetime)
            native_date = activity.activity_start_datetime.astimezone(
                SANTIAGO_TZ
            ).date()

            activity_type_val = (
                activity.activity_type.value
                if hasattr(activity.activity_type, "value")
                else str(activity.activity_type)
            )

            grouped_staff[staff_id]["activities"].append(
                StaffActivityReportItem(
                    activity_id=activity.id_activity,
                    activity_date=formatted_date,
                    activity_date_raw=native_date,
                    activity_type=activity_type_val,
                    duration_hours=hours,
                    payment_clp=payment,
                )
            )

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

        total_global_hours = round(sum(s.total_hours for s in summary_items), 2)
        total_global_payment = sum(s.total_payment_clp for s in summary_items)

        return PaymentReportPreviewResponse(
            month=month,
            year=year,
            total_staff=len(summary_items),
            total_hours=total_global_hours,
            total_payment_clp=total_global_payment,
            items=summary_items,
        )

    async def export_payment_report_excel(
        self,
        month: int,
        year: int,
        export_type: PaymentReportExportType = PaymentReportExportType.DAILY,
    ) -> tuple[io.BytesIO, str]:
        """Exporta la planilla mensual de pagos en formato XLSX en memoria para streaming.

        Soporta la exportación en dos modalidades:
        - DAILY: Detalle de actividades asistidas sobre plantilla_pagos.xlsx con fechas nativas.
        - SBL: Consolidado mensual acumulado por laborante sobre plantilla_sbl.xlsx para Finanzas.

        Args:
            month (int): Mes del reporte (1-12).
            year (int): Año del reporte.
            export_type (PaymentReportExportType, optional): DAILY o SBL. Defaults to DAILY.

        Returns:
            tuple[io.BytesIO, str]: Buffer binario posicionado al inicio y nombre sugerido del archivo.
        """
        report = await self.get_payment_report(month, year)

        if export_type == PaymentReportExportType.SBL:
            template_path = TEMPLATES_DIR / "plantilla_sbl.xlsx"
            headers = ["MATRICULA", "COMETIDO", "C.C", "MONTO", "Nº MES PAGO"]
            rows = [
                [
                    item.enrollment_number,
                    "",  # COMETIDO en blanco
                    "",  # C.C en blanco
                    item.total_payment_clp,
                    month,
                ]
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
            rows = []
            for item in report.items:
                for act in item.activities:
                    hourly_rate = (
                        round(act.payment_clp / act.duration_hours, 2)
                        if act.duration_hours > 0
                        else 0.0
                    )
                    rows.append(
                        [
                            act.activity_date_raw,
                            item.staff_name,
                            item.enrollment_number,
                            act.activity_type.capitalize(),
                            act.duration_hours,
                            hourly_rate,
                            act.payment_clp,
                        ]
                    )
            filename = f"planilla_pagos_detalle_{year}_{month:02d}.xlsx"

        if template_path.exists():
            buffer = ExcelGenerator.generate_from_template(
                template_path=template_path,
                rows=rows,
                start_row=2,
            )
        else:
            sheet_title = f"{export_type.value.upper()}_{year}_{month:02d}"
            buffer = ExcelGenerator.generate_tabular_sheet(
                headers=headers,
                rows=rows,
                sheet_title=sheet_title,
            )

        return buffer, filename


# Alias para retrocompatibilidad
PaymentReportService = ReportService
