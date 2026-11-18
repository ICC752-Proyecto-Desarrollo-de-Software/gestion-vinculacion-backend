"""Pruebas unitarias del motor de renderizado PDF en memoria (`PdfGenerator`)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.shared.document_generation.pdf_service import (
    CertificateActivityItem,
    CertificatePdfPayload,
    PdfGenerator,
)


def test_generate_work_certificate_in_memory() -> None:
    """Verifica que PdfGenerator compile un documento PDF válido en memoria sin tocar disco."""
    payload = CertificatePdfPayload(
        folio="UFRO-DVT-2026-TEST0001",
        issued_at=datetime(2026, 11, 18, 12, 0, tzinfo=ZoneInfo("America/Santiago")),
        student_full_name="Agustín Raposo Méndez",
        student_rut="12345678-9",
        student_enrollment_number="20234567823",
        degree_name="Ingeniería Civil Informática",
        total_hours=6.5,
        total_activities=2,
        activities=[
            CertificateActivityItem(
                activity_date="10-oct",
                activity_type="charla",
                duration_hours=2.5,
            ),
            CertificateActivityItem(
                activity_date="15-nov",
                activity_type="feria",
                duration_hours=4.0,
            ),
        ],
    )

    buffer = PdfGenerator.generate_work_certificate(payload)
    content = buffer.getvalue()

    assert buffer.tell() == 0
    assert content.startswith(b"%PDF-")
    assert b"%%EOF" in content
    assert len(content) > 1000
