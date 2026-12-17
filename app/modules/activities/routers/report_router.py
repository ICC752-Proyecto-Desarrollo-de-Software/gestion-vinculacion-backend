"""Router de endpoints REST para reportería, exportación de pagos y KPIs de actividades."""

from datetime import date

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.activities.schemas.report_schema import (
    LaboranteKpiResponse,
    PaymentReportExportType,
    PaymentReportPreviewResponse,
)
from app.modules.activities.services.report_service import ReportService

router = APIRouter(
    prefix="/reports",
    tags=["Reportes"],
)


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar operatividad del router de reportes",
)
async def reports_status() -> dict[str, str]:
    """Comprueba que el router de reportes está operativo."""
    return {"status": "ok", "message": "El módulo reports está operativo."}


@router.get(
    "/my-kpis",
    response_model=LaboranteKpiResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar KPIs personales del laborante autenticado (Solo Laborante)",
)
async def get_my_kpis(
    month: int | None = Query(
        default=None,
        ge=1,
        le=12,
        description="Mes del periodo a consultar (1-12). Por defecto, mes actual en Santiago.",
    ),
    year: int | None = Query(
        default=None,
        ge=2020,
        le=2100,
        description="Año del periodo a consultar (2020-2100). Por defecto, año actual en Santiago.",
    ),
    db: AsyncSession = Depends(get_db),
    user: FirebaseUserSchema = Depends(student_staff_guard),
) -> LaboranteKpiResponse:
    """Retorna las métricas de actividades, horas y remuneración del laborante para el mes indicado y el previo."""
    service = ReportService(db)
    return await service.get_my_kpis(firebase_user=user, month=month, year=year)


@router.get(
    "/payments",
    response_model=PaymentReportPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Previsualizar reporte mensual consolidado de pagos (Solo Coordinador)",
)
async def preview_payment_report(
    month: int = Query(..., description="Mes contable a liquidar (1-12)"),
    year: int = Query(..., description="Año contable a liquidar (>= 2020)"),
    start_date: date | None = Query(
        default=None,
        description="Fecha de inicio personalizada para el corte de asistencias (YYYY-MM-DD)",
    ),
    end_date: date | None = Query(
        default=None,
        description="Fecha de término personalizada para el corte de asistencias (YYYY-MM-DD)",
    ),
    db: AsyncSession = Depends(get_db),
    _user: FirebaseUserSchema = Depends(coordinator_guard),
) -> PaymentReportPreviewResponse:
    """Retorna la consolidación mensual de horas y remuneraciones calculadas por laborante."""
    service = ReportService(db)
    return await service.get_payment_report(
        month=month,
        year=year,
        start_date=start_date,
        end_date=end_date,
    )


@router.get(
    "/payments/export",
    status_code=status.HTTP_200_OK,
    summary="Descargar planilla mensual de liquidación en Excel XLSX (Solo Coordinador)",
)
async def export_payment_report(
    month: int = Query(..., description="Mes contable a liquidar (1-12)"),
    year: int = Query(..., description="Año contable a liquidar (>= 2020)"),
    export_type: PaymentReportExportType = Query(
        default=PaymentReportExportType.DAILY,
        description="Modalidad de exportación: 'daily' para detalle de actividades o 'sbl' para consolidado de Finanzas.",
    ),
    start_date: date | None = Query(
        default=None,
        description="Fecha de inicio personalizada para el corte de asistencias (YYYY-MM-DD)",
    ),
    end_date: date | None = Query(
        default=None,
        description="Fecha de término personalizada para el corte de asistencias (YYYY-MM-DD)",
    ),
    db: AsyncSession = Depends(get_db),
    _user: FirebaseUserSchema = Depends(coordinator_guard),
) -> StreamingResponse:
    """Genera en memoria y transmite en streaming la planilla Excel de liquidación."""
    service = ReportService(db)
    buffer, filename = await service.export_payment_report_excel(
        month=month,
        year=year,
        export_type=export_type,
        start_date=start_date,
        end_date=end_date,
    )

    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )
