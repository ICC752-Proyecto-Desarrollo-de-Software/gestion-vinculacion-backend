"""DTOs y utilitarios genéricos de paginación para el sistema.
Provee esquemas reutilizables para paginar respuestas en cualquier módulo de negocio.
"""

import math
from collections.abc import Sequence

from pydantic import BaseModel, Field


class PaginationParams(BaseModel):
    """Parámetros de entrada estándar para solicitudes paginadas."""

    page: int = Field(
        default=1,
        ge=1,
        description="Número de página (1-indexado).",
        examples=[1],
    )
    page_size: int = Field(
        default=20,
        ge=1,
        le=100,
        description="Cantidad máxima de registros por página.",
        examples=[20],
    )

    @property
    def offset(self) -> int:
        """Calcula el offset numérico para consultas SQL o rebanado de listas."""
        return (self.page - 1) * self.page_size


class PaginatedResponse[T](BaseModel):
    """Esquema de respuesta genérico para resultados paginados."""

    items: list[T] = Field(
        default_factory=list,
        description="Lista de elementos pertenecientes a la página actual.",
    )
    total: int = Field(
        ...,
        ge=0,
        description="Cantidad total de elementos existentes en toda la colección.",
        examples=[100],
    )
    page: int = Field(
        ...,
        ge=1,
        description="Número de página actual devuelta.",
        examples=[1],
    )
    page_size: int = Field(
        ...,
        ge=1,
        description="Cantidad de elementos por página solicitada.",
        examples=[20],
    )
    total_pages: int = Field(
        ...,
        ge=0,
        description="Cantidad total de páginas disponibles.",
        examples=[5],
    )

    @classmethod
    def create(
        cls,
        items: Sequence[T],
        total: int,
        params: PaginationParams,
    ) -> PaginatedResponse[T]:
        """Método de fábrica para construir una respuesta paginada a partir de los datos y parámetros."""
        total_pages = math.ceil(total / params.page_size) if params.page_size > 0 else 0
        return cls(
            items=list(items),
            total=total,
            page=params.page,
            page_size=params.page_size,
            total_pages=total_pages,
        )
