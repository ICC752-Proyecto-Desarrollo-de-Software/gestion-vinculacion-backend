"""Módulo de emisión, consulta y descarga de constancias de participación (`certificates`)."""

from app.modules.certificates.routers.certificate_router import (
    router as certificates_router,
)

__all__ = ["certificates_router"]
