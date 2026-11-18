"""Esquemas Pydantic para la emisión, consulta y supervisión de constancias (PDF)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CertificateActivitySnapshotItem(BaseModel):
    """Detalle individual de una actividad acreditada dentro de una constancia."""

    activity_id: str = Field(..., description="Identificador de la actividad")
    activity_date: str = Field(..., description="Fecha formateada de la actividad")
    activity_type: str = Field(..., description="Tipo de actividad realizada")
    duration_hours: float = Field(
        ..., ge=0, description="Horas validadas en la actividad"
    )


class CertificateResponse(BaseModel):
    """Metadatos de una constancia emitida para vista del laborante."""

    model_config = ConfigDict(from_attributes=True)

    id_certificate: int = Field(..., description="ID único del certificado")
    folio: str = Field(..., description="Folio único de autenticidad institucional")
    id_staff: int = Field(..., description="ID del laborante titular")
    total_hours: float = Field(..., ge=0, description="Total de horas acreditadas")
    total_activities: int = Field(
        ..., ge=1, description="Cantidad de actividades validadas"
    )
    issued_at: datetime = Field(..., description="Fecha y hora de emisión")
    activities: list[CertificateActivitySnapshotItem] = Field(
        default_factory=list,
        description="Desglose de actividades acreditadas en el certificado",
    )


class CoordinatorCertificateItemResponse(BaseModel):
    """Vista administrativa de un certificado emitido para supervisión de coordinación."""

    id_certificate: int = Field(..., description="ID único del certificado")
    folio: str = Field(..., description="Folio único de autenticidad")
    id_staff: int = Field(..., description="ID del laborante")
    staff_name: str = Field(..., description="Nombre completo del laborante")
    staff_rut: str = Field(..., description="RUT del laborante")
    enrollment_number: str = Field(..., description="Número de matrícula UFRO")
    degree_name: str = Field(..., description="Carrera del laborante")
    total_hours: float = Field(..., ge=0, description="Total de horas acreditadas")
    total_activities: int = Field(
        ..., ge=1, description="Total de actividades acreditadas"
    )
    issued_at: datetime = Field(..., description="Fecha y hora de emisión")
