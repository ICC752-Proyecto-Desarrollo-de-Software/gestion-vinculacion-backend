"""Esquemas Pydantic para el catálogo académico (facultades y carreras)."""

from pydantic import BaseModel, ConfigDict, Field


class FacultyResponse(BaseModel):
    """Respuesta con los datos de una facultad universitaria."""

    model_config = ConfigDict(from_attributes=True)

    id_faculty: int = Field(..., description="Identificador único de la facultad")
    faculty_name: str = Field(..., description="Nombre formal de la facultad")
    faculty_alias: str | None = Field(
        None, description="Abreviación o sigla de la facultad (ej: FICA)"
    )


class DegreeResponse(BaseModel):
    """Respuesta con los datos de una carrera universitaria y su facultad asociada."""

    model_config = ConfigDict(from_attributes=True)

    id_degree: int = Field(..., description="Identificador único de la carrera")
    degree_name: str = Field(..., description="Nombre formal de la carrera")
    id_faculty: int = Field(..., description="Identificador de la facultad asociada")
    faculty_name: str | None = Field(
        None, description="Nombre formal de la facultad asociada"
    )
    faculty_alias: str | None = Field(
        None, description="Sigla de la facultad asociada"
    )
