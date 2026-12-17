"""Esquemas Pydantic para el reporte y liquidación mensual de pagos a laborantes."""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class PaymentReportExportType(StrEnum):
    """Formatos de exportación de planillas de pago."""

    DAILY = "daily"
    SBL = "sbl"


class StaffActivityReportItem(BaseModel):
    """Detalle de una actividad asistida por un laborante en el periodo."""

    model_config = ConfigDict(from_attributes=True)

    activity_id: str = Field(description="Identificador de la actividad")
    activity_date: str = Field(
        description="Fecha formateada en formato regional (ej. '21-sept')"
    )
    activity_date_raw: date = Field(description="Fecha nativa de la actividad")
    activity_type: str = Field(description="Tipo de actividad")
    duration_hours: float = Field(description="Duración efectiva en horas")
    hourly_payment_clp: int = Field(
        description="Tarifa en CLP por hora de trabajo de la actividad"
    )
    payment_clp: int = Field(
        description="Remuneración en CLP devengada por la actividad"
    )


class StaffPaymentSummaryItem(BaseModel):
    """Resumen consolidado de horas y pagos por laborante en el periodo."""

    model_config = ConfigDict(from_attributes=True)

    id_staff: int = Field(description="Identificador del laborante")
    enrollment_number: str = Field(description="Número de matrícula universitaria UFRO")
    staff_name: str = Field(description="Nombre completo del laborante")
    degree_name: str = Field(description="Nombre de la carrera")
    total_activities: int = Field(
        description="Cantidad de actividades asistidas con confirmación"
    )
    total_hours: float = Field(description="Total acumulado de horas trabajadas")
    total_payment_clp: int = Field(description="Monto total a pagar en pesos chilenos")
    activities: list[StaffActivityReportItem] = Field(
        default_factory=list,
        description="Lista de actividades asistidas que componen el total",
    )


class PaymentReportPreviewResponse(BaseModel):
    """Respuesta estructurada para la previsualización de nómina mensual en UI."""

    model_config = ConfigDict(from_attributes=True)

    month: int = Field(description="Mes consultado (1-12)")
    year: int = Field(description="Año consultado")
    start_date: date | None = Field(
        default=None,
        description="Fecha inicial efectiva del periodo liquidado (inclusiva)",
    )
    end_date: date | None = Field(
        default=None,
        description="Fecha de término efectiva del periodo liquidado (inclusiva)",
    )
    total_staff: int = Field(
        description="Total de laborantes con actividades asistidas"
    )
    total_hours: float = Field(
        description="Suma total de horas de todos los laborantes"
    )
    total_payment_clp: int = Field(description="Monto global acumulado a liquidar")
    items: list[StaffPaymentSummaryItem] = Field(
        default_factory=list,
        description="Detalle por laborante",
    )


class LaboranteKpiItem(BaseModel):
    """Métricas agregadas de actividades, horas y remuneración de un laborante en un periodo."""

    model_config = ConfigDict(from_attributes=True)

    activities_attended: int = Field(
        ge=0,
        description="Número de actividades con asistencia confirmada",
    )
    total_hours: float = Field(
        ge=0.0,
        description="Total de horas trabajadas redondeadas a dos decimales",
    )
    total_payment_clp: int = Field(
        ge=0,
        description="Monto total liquidado en pesos chilenos",
    )


# Alias para compatibilidad semántica con especificaciones previas
PeriodKpiItem = LaboranteKpiItem


class LaboranteKpiResponse(BaseModel):
    """Respuesta comparativa de KPIs personales del laborante para periodo actual y previo."""

    model_config = ConfigDict(from_attributes=True)

    month: int = Field(description="Mes consultado (1-12)")
    year: int = Field(description="Año consultado")
    current: LaboranteKpiItem = Field(
        description="Métricas correspondientes al periodo mensual consultado"
    )
    previous: LaboranteKpiItem = Field(
        description="Métricas correspondientes al mes cronológico anterior"
    )


# Alias para compatibilidad semántica con especificaciones previas
StaffKpiResponse = LaboranteKpiResponse
