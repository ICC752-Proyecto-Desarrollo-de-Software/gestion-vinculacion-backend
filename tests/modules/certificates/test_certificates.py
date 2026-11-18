"""Pruebas unitarias y de endpoints para el módulo `certificates` (RF-15, RN-05)."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import (
    auth_guard,
    coordinator_guard,
    student_staff_guard,
)
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.activities.models.activity_model import ActivityType
from app.modules.certificates.routers.certificate_router import (
    router as certificates_router,
)
from app.modules.certificates.services.certificate_service import CertificateService
from app.modules.student_staff.models.student_staff_model import StaffStatus

SANTIAGO_TZ = ZoneInfo("America/Santiago")


def _make_fake_staff(
    id_staff: int = 10,
    email: str = "laborante@ufromail.cl",
    status: StaffStatus = StaffStatus.APPROVED,
) -> SimpleNamespace:
    return SimpleNamespace(
        id_staff=id_staff,
        staff_rut="21345678-9",
        staff_enrollment_number="21345678923",
        staff_status=status,
        user=SimpleNamespace(
            user_name="Agustín",
            user_lastname="Raposo",
            user_email=email,
        ),
        degree=SimpleNamespace(degree_name="Ingeniería Civil Informática"),
    )


def _make_fake_activity(
    id_activity: str = "act-1",
    hours: int = 3,
) -> SimpleNamespace:
    start = datetime(2026, 10, 15, 9, 0, tzinfo=SANTIAGO_TZ)
    end = datetime(2026, 10, 15, 9 + hours, 0, tzinfo=SANTIAGO_TZ)
    return SimpleNamespace(
        id_activity=id_activity,
        activity_start_datetime=start,
        activity_end_datetime=end,
        activity_type=ActivityType.TALK,
    )


def test_generate_certificate_fails_without_validated_activities() -> None:
    """Verifica que no sea posible emitir constancias a laborantes sin horas validadas."""
    import asyncio

    db = AsyncMock()
    service = CertificateService(db)
    user = FirebaseUserSchema(
        uid="uid-1", email="laborante@ufromail.cl", name="Agustín"
    )

    with (
        patch(
            "app.modules.certificates.services.certificate_service.student_staff_repository.get_staff_by_email",
            new=AsyncMock(return_value=_make_fake_staff()),
        ),
        patch(
            "app.modules.certificates.services.certificate_service.certificate_repository.get_all_validated_activities_for_staff",
            new=AsyncMock(return_value=[]),
        ),
    ):
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(service.generate_certificate(user))

        assert exc_info.value.status_code == 400
        assert "asistencia validada" in exc_info.value.detail


def test_generate_certificate_success() -> None:
    """Verifica la emisión exitosa de una constancia cuando existen actividades aprobadas."""
    import asyncio

    db = AsyncMock()
    service = CertificateService(db)
    user = FirebaseUserSchema(
        uid="uid-1", email="laborante@ufromail.cl", name="Agustín"
    )
    fake_staff = _make_fake_staff(id_staff=10)
    fake_act = _make_fake_activity(id_activity="act-101", hours=4)

    async def _fake_create(_session: object, cert: object) -> object:
        cert.id_certificate = 1  # type: ignore[attr-defined]
        return cert

    with (
        patch(
            "app.modules.certificates.services.certificate_service.student_staff_repository.get_staff_by_email",
            new=AsyncMock(return_value=fake_staff),
        ),
        patch(
            "app.modules.certificates.services.certificate_service.certificate_repository.get_all_validated_activities_for_staff",
            new=AsyncMock(return_value=[fake_act]),
        ),
        patch(
            "app.modules.certificates.services.certificate_service.certificate_repository.create_certificate",
            new=AsyncMock(side_effect=_fake_create),
        ),
    ):
        res = asyncio.run(service.generate_certificate(user))

        assert res.id_certificate == 1
        assert res.id_staff == 10
        assert res.total_hours == 4.0
        assert res.total_activities == 1
        assert res.folio.startswith("UFRO-DVT-")
        assert len(res.activities) == 1


def test_strict_privacy_rn05_blocks_other_student_download() -> None:
    """RN-05: Un laborante no puede descargar la constancia perteneciente a otro laborante."""
    import asyncio

    db = AsyncMock()
    service = CertificateService(db)
    intruder_user = FirebaseUserSchema(
        uid="uid-2", email="otro@ufromail.cl", name="Otro"
    )

    fake_db_user = SimpleNamespace(
        role=SimpleNamespace(role_type="laborante"),
        coordinator=None,
    )
    cert_owned_by_staff_10 = SimpleNamespace(
        id_certificate=99,
        cert_folio="UFRO-DVT-2026-ABCD1234",
        cert_id_staff=10,
        cert_total_hours=3.0,
        cert_total_activities=1,
        cert_activities_snapshot=[],
        cert_issued_at=datetime.now(SANTIAGO_TZ),
        student_staff=_make_fake_staff(id_staff=10),
    )
    intruder_staff_20 = _make_fake_staff(id_staff=20, email="otro@ufromail.cl")

    with (
        patch(
            "app.modules.certificates.services.certificate_service.auth_repository.get_user_by_email",
            new=AsyncMock(return_value=fake_db_user),
        ),
        patch(
            "app.modules.certificates.services.certificate_service.certificate_repository.get_certificate_by_id",
            new=AsyncMock(return_value=cert_owned_by_staff_10),
        ),
        patch(
            "app.modules.certificates.services.certificate_service.student_staff_repository.get_staff_by_email",
            new=AsyncMock(return_value=intruder_staff_20),
        ),
    ):
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(service.download_certificate_pdf(99, intruder_user))

        assert exc_info.value.status_code == 403
        assert "RN-05" in exc_info.value.detail


def test_download_endpoint_returns_valid_pdf_stream() -> None:
    """Verifica que GET /certificates/{id}/download entregue application/pdf y Content-Disposition."""
    app = FastAPI()
    app.include_router(certificates_router)

    fake_user = FirebaseUserSchema(
        uid="uid-1", email="laborante@ufromail.cl", name="Agustín"
    )
    app.dependency_overrides[auth_guard] = lambda: fake_user
    app.dependency_overrides[student_staff_guard] = lambda: fake_user
    app.dependency_overrides[coordinator_guard] = lambda: fake_user
    app.dependency_overrides[get_db] = lambda: MagicMock()

    fake_db_user = SimpleNamespace(
        role=SimpleNamespace(role_type="laborante"),
        coordinator=None,
    )
    owner_staff = _make_fake_staff(id_staff=10)
    fake_cert = SimpleNamespace(
        id_certificate=5,
        cert_folio="UFRO-DVT-2026-CAFE0001",
        cert_id_staff=10,
        cert_total_hours=3.0,
        cert_total_activities=1,
        cert_activities_snapshot=[
            {
                "activity_id": "act-1",
                "activity_date": "15-oct",
                "activity_type": "charla",
                "duration_hours": 3.0,
            }
        ],
        cert_issued_at=datetime(2026, 11, 18, 10, 0, tzinfo=SANTIAGO_TZ),
        student_staff=owner_staff,
    )

    with (
        patch(
            "app.modules.certificates.services.certificate_service.auth_repository.get_user_by_email",
            new=AsyncMock(return_value=fake_db_user),
        ),
        patch(
            "app.modules.certificates.services.certificate_service.certificate_repository.get_certificate_by_id",
            new=AsyncMock(return_value=fake_cert),
        ),
        patch(
            "app.modules.certificates.services.certificate_service.student_staff_repository.get_staff_by_email",
            new=AsyncMock(return_value=owner_staff),
        ),
    ):
        client = TestClient(app)
        response = client.get("/certificates/5/download")

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert (
            'attachment; filename="Constancia_UFRO-DVT-2026-CAFE0001.pdf"'
            in response.headers["content-disposition"]
        )
        assert response.content.startswith(b"%PDF-")
