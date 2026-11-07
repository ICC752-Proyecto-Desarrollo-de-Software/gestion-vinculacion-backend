"""Módulo transversal para generación y exportación de documentos ofimáticos en memoria."""

from app.shared.document_generation.excel_service import (
    ExcelGenerator,
    format_short_date,
)

__all__ = ["ExcelGenerator", "format_short_date"]
