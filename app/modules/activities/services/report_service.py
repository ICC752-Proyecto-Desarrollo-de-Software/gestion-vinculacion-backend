"""Servicio de negocio para la consolidación, previsualización, exportación de reportes y KPIs."""

import asyncio
import io
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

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
from app.modules.student_staff.models.student_staff_model import StaffStatus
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
)


class ReportService:
    """Orquesta la consolidación mensual de asistencias, honorarios y KPIs de laborantes."""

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
        return compute_month_bounds(month, year)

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

    @staticmethod
    def _compute_activity_payment(activity: Activity) -> int:
        """Calcula los honorarios devengados en CLP por una actividad asistida.

        Multiplica la tarifa por hora (activity_hourly_payment) por la duración
        exacta en horas, aplicando redondeo HALF_UP al entero más cercano.
        Si la tarifa no está definida o la duración es menor o igual a cero, retorna 0.

        Args:
            activity (Activity): Entidad de actividad con marcas de tiempo y tarifa horaria.

        Returns:
            int: Monto devengado en CLP redondeado con ROUND_HALF_UP.
        """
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

    async def get_my_kpis(
        self,
        firebase_user: FirebaseUserSchema | str,
        month: int | None = None,
        year: int | None = None,
    ) -> LaboranteKpiResponse:
        """Calcula los indicadores clave de desempeño (KPIs) personales del laborante autenticado.

        Compara las métricas del periodo mensual solicitado contra el mes cronológico inmediatamente anterior.

        Args:
            firebase_user (FirebaseUserSchema | str): Usuario autenticado o correo institucional.
            month (int | None): Mes a consultar (1-12). Si es None, usa el mes actual en Santiago.
            year (int | None): Año a consultar (2020-2100). Si es None, usa el año actual en Santiago.

        Returns:
            LaboranteKpiResponse: KPIs del periodo actual y del periodo previo.

        Raises:
            HTTPException: 400 si el periodo es inválido; 403 si el usuario no tiene perfil de laborante aprobado.
        """
        now_santiago = datetime.now(SANTIAGO_TZ)
        resolved_month = now_santiago.month if month is None else month
        resolved_year = now_santiago.year if year is None else year

        self._validate_period(resolved_month, resolved_year)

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

        current_start, current_end = compute_month_bounds(resolved_month, resolved_year)
        prev_month, prev_year = get_previous_month(resolved_month, resolved_year)
        prev_start, prev_end = compute_month_bounds(prev_month, prev_year)

        current_activities = (
            await report_repository.get_staff_attended_activities_in_range(
                self.session, staff.id_staff, current_start, current_end
            )
        )
        previous_activities = (
            await report_repository.get_staff_attended_activities_in_range(
                self.session, staff.id_staff, prev_start, prev_end
            )
        )

        def _aggregate(activities: list[Activity]) -> LaboranteKpiItem:
            total_hours = round(
                sum(self._compute_activity_hours(act) for act in activities), 2
            )
            total_payment = sum(
                self._compute_activity_payment(act) for act in activities
            )
            return LaboranteKpiItem(
                activities_attended=len(activities),
                total_hours=total_hours,
                total_payment_clp=total_payment,
            )

        return LaboranteKpiResponse(
            month=resolved_month,
            year=resolved_year,
            current=_aggregate(current_activities),
            previous=_aggregate(previous_activities),
        )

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
            payment = self._compute_activity_payment(activity)
            hourly_payment = activity.activity_hourly_payment or 0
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
                    hourly_payment_clp=hourly_payment,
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
                    rows.append(
                        [
                            act.activity_date_raw,
                            item.staff_name,
                            item.enrollment_number,
                            act.activity_type.capitalize(),
                            act.duration_hours,
                            act.hourly_payment_clp,
                            act.payment_clp,
                        ]
                    )
            filename = f"planilla_pagos_detalle_{year}_{month:02d}.xlsx"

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
