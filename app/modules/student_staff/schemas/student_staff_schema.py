"""Esquemas Pydantic para el módulo student_staff."""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class StaffProfileStatus(StrEnum):
    """Estados del perfil de laborante expuestos por la API."""

    WITHOUT_PROFILE = "sin_perfil"
    PENDING = "pendiente"
    APPROVED = "aprobado"
    REJECTED = "rechazado"


class DegreeInfo(BaseModel):
    """Información básica de la carrera y facultad a la que pertenece el laborante."""

    model_config = ConfigDict(from_attributes=True)

    id_degree: int
    degree_name: str
    faculty_name: str | None = None
    faculty_alias: str | None = None


class StaffProfileCreate(BaseModel):
    """Datos necesarios para registrar el perfil de un laborante."""

    rut: str = Field(
        ...,
        max_length=12,
        description="RUT normalizado sin puntos y con guion (ej: 12345678-9)",
    )
    birth_date: date = Field(..., description="Fecha de nacimiento del laborante")
    enrollment_number: str = Field(
        ...,
        max_length=20,
        description="Número de matrícula UFRO (ej: 20230001)",
    )
    id_degree: int = Field(
        ..., description="Identificador de la carrera en el catálogo"
    )
    phone: str | None = Field(
        None, max_length=20, description="Número de teléfono de contacto"
    )


class StaffProfileResponse(BaseModel):
    """Respuesta con los datos de perfil y estado del laborante."""

    model_config = ConfigDict(from_attributes=True)

    id_staff: int | None = None
    user_email: str
    user_name: str | None = None
    user_lastname: str | None = None
    user_phone: str | None = None
    status: StaffProfileStatus
    rut: str | None = None
    birth_date: date | None = None
    enrollment_number: str | None = None
    degree: DegreeInfo | None = None


class StaffStatusUpdate(BaseModel):
    """Actualización del estado del laborante por parte de un coordinador."""

    status: StaffProfileStatus = Field(
        ...,
        description="Nuevo estado del laborante: 'aprobado', 'rechazado' o 'pendiente'",
    )
