"""Router de endpoints REST para emisión, consulta y descarga de constancias (PDF)."""

from fastapi import APIRouter, Depends, Path, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import (
    auth_guard,
    coordinator_guard,
    student_staff_guard,
)
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.certificates.schemas.certificate_schema import (
    CertificateResponse,
    CoordinatorCertificateItemResponse,
)
from app.modules.certificates.services.certificate_service import CertificateService

router = APIRouter(
    prefix="/certificates",
    tags=["Constancias"],
)


@router.post(
    "/generate",
    response_model=CertificateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Solicitar la emisión de una constancia oficial de participación (Solo Laborante)",
)
async def generate_certificate(
    db: AsyncSession = Depends(get_db),
    user: FirebaseUserSchema = Depends(student_staff_guard),
) -> CertificateResponse:
    """Verifica las horas validadas del laborante y emite un nuevo certificado con folio único."""
    service = CertificateService(db)
    return await service.generate_certificate(firebase_user=user)


@router.get(
    "/my-certificates",
    response_model=list[CertificateResponse],
    status_code=status.HTTP_200_OK,
    summary="Consultar historial propio de constancias emitidas (Solo Laborante)",
)
async def get_my_certificates(
    db: AsyncSession = Depends(get_db),
    user: FirebaseUserSchema = Depends(student_staff_guard),
) -> list[CertificateResponse]:
    """Retorna el listado histórico de constancias pertenecientes al laborante autenticado."""
    service = CertificateService(db)
    return await service.list_my_certificates(firebase_user=user)


@router.get(
    "/",
    response_model=list[CoordinatorCertificateItemResponse],
    status_code=status.HTTP_200_OK,
    summary="Consultar catálogo histórico de constancias emitidas (Solo Coordinador)",
)
async def list_all_certificates(
    db: AsyncSession = Depends(get_db),
    _user: FirebaseUserSchema = Depends(coordinator_guard),
) -> list[CoordinatorCertificateItemResponse]:
    """Vista administrativa para que coordinación supervise todos los certificados emitidos."""
    service = CertificateService(db)
    return await service.list_all_certificates_for_coordinator()


@router.get(
    "/{id}/download",
    response_class=StreamingResponse,
    status_code=status.HTTP_200_OK,
    summary="Descargar constancia en formato PDF mediante streaming",
)
async def download_certificate(
    id: int = Path(..., gt=0, description="Identificador único del certificado"),
    db: AsyncSession = Depends(get_db),
    user: FirebaseUserSchema = Depends(auth_guard),
) -> StreamingResponse:
    """Transfiere el PDF renderizado en memoria aplicando control de privacidad RN-05."""
    service = CertificateService(db)
    pdf_buffer, filename = await service.download_certificate_pdf(
        certificate_id=id,
        firebase_user=user,
    )

    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )
