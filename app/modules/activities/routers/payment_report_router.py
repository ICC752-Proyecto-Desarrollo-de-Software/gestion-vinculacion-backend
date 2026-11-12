"""Router de endpoints REST para la reportería y exportación de pagos de actividades."""

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import coordinator_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.activities.schemas.payment_report_schema import (
    PaymentReportExportType,
    PaymentReportPreviewResponse,
)
from app.modules.activities.services.payment_report_service import PaymentReportService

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
    "/payments",
    response_model=PaymentReportPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Previsualizar reporte mensual consolidado de pagos (Solo Coordinador)",
)
async def preview_payment_report(
    month: int = Query(..., description="Mes del periodo a liquidar (1-12)"),
    year: int = Query(..., description="Año del periodo a liquidar (>= 2020)"),
    db: AsyncSession = Depends(get_db),
    _user: FirebaseUserSchema = Depends(coordinator_guard),
) -> PaymentReportPreviewResponse:
    """Retorna la consolidación mensual de horas y remuneraciones calculadas por laborante."""
    service = PaymentReportService(db)
    return await service.get_payment_report(month=month, year=year)


@router.get(
    "/payments/export",
    status_code=status.HTTP_200_OK,
    summary="Descargar planilla mensual de liquidación en Excel XLSX (Solo Coordinador)",
)
async def export_payment_report(
    month: int = Query(..., description="Mes del periodo a liquidar (1-12)"),
    year: int = Query(..., description="Año del periodo a liquidar (>= 2020)"),
    export_type: PaymentReportExportType = Query(
        default=PaymentReportExportType.DAILY,
        description="Modalidad de exportación: 'daily' para detalle de actividades o 'sbl' para consolidado de Finanzas.",
    ),
    db: AsyncSession = Depends(get_db),
    _user: FirebaseUserSchema = Depends(coordinator_guard),
) -> StreamingResponse:
    """Genera en memoria y transmite en streaming la planilla Excel de liquidación."""
    service = PaymentReportService(db)
    buffer, filename = await service.export_payment_report_excel(
        month=month, year=year, export_type=export_type
    )

    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )
