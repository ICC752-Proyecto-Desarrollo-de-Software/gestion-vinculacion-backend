"""Pruebas de integración para emisión, listado y descarga de constancias PDF (RN-05)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi import status
from sqlalchemy import select

from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.certificates.models.certificate_model import Certificate
from tests.integration.conftest import (
    IntegrationEnv,
    seed_academic_catalog,
    seed_approved_student_staff,
    seed_coordinator,
)

SANTIAGO_TZ = ZoneInfo("America/Santiago")


@pytest.mark.anyio
async def test_certificates_generation_listing_and_rn05_download_on_real_app(
    integration_env: IntegrationEnv,
) -> None:
    """Valida flujo completo de /api/certificates/* contra PostgreSQL 18 y app.main:app."""
    async with integration_env.session_maker() as session:
        _, degrees = await seed_academic_catalog(session)
        coord = await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.cert@ufrontera.cl",
            token="token-coord-cert",
        )
        staff_owner = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="titular.cert@ufromail.cl",
            rut="20100200-3",
            enrollment_number="2022900",
            token="token-owner-cert",
            name="Valentina",
            lastname="Araya",
        )
        staff_other = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="otro.cert@ufromail.cl",
            rut="20300400-5",
            enrollment_number="2022901",
            token="token-other-cert",
            name="Nicolás",
            lastname="Fuentes",
        )

    # 1. Sin actividades asistidas -> 400
    res_empty = await integration_env.client.post(
        "/api/certificates/generate",
        headers=integration_env.auth_headers("token-owner-cert"),
    )
    assert res_empty.status_code == status.HTTP_400_BAD_REQUEST

    # 2. Sembrar 1 asistida (3h), 1 cancelada con attended=True, y 1 ausente (attended=False)
    async with integration_env.session_maker() as session:
        act_valid = Activity(
            id_activity="cert-act-valid",
            activity_start_datetime=datetime(2026, 11, 5, 10, 0, tzinfo=SANTIAGO_TZ),
            activity_end_datetime=datetime(2026, 11, 5, 13, 0, tzinfo=SANTIAGO_TZ),
            activity_type=ActivityType.TALK,
            activity_status=ActivityStatus.FINISHED,
            activity_hourly_payment=10000,
            activity_id_coordinator=coord.id_coordinator,
        )
        act_canc = Activity(
            id_activity="cert-act-cancelled",
            activity_start_datetime=datetime(2026, 11, 6, 10, 0, tzinfo=SANTIAGO_TZ),
            activity_end_datetime=datetime(2026, 11, 6, 12, 0, tzinfo=SANTIAGO_TZ),
            activity_type=ActivityType.FAIR,
            activity_status=ActivityStatus.CANCELLED,
            activity_hourly_payment=10000,
            activity_id_coordinator=coord.id_coordinator,
        )
        act_absent = Activity(
            id_activity="cert-act-absent",
            activity_start_datetime=datetime(2026, 11, 7, 10, 0, tzinfo=SANTIAGO_TZ),
            activity_end_datetime=datetime(2026, 11, 7, 12, 0, tzinfo=SANTIAGO_TZ),
            activity_type=ActivityType.VOCATIONAL_WORKSHOP,
            activity_status=ActivityStatus.FINISHED,
            activity_hourly_payment=10000,
            activity_id_coordinator=coord.id_coordinator,
        )
        session.add_all([act_valid, act_canc, act_absent])
        await session.flush()

        session.add_all(
            [
                ActivityStaff(
                    act_staff_id_activity="cert-act-valid",
                    act_staff_id_staff=staff_owner.id_staff,
                    act_staff_attended=True,
                ),
                ActivityStaff(
                    act_staff_id_activity="cert-act-cancelled",
                    act_staff_id_staff=staff_owner.id_staff,
                    act_staff_attended=True,
                ),
                ActivityStaff(
                    act_staff_id_activity="cert-act-absent",
                    act_staff_id_staff=staff_owner.id_staff,
                    act_staff_attended=False,
                ),
            ]
        )
        await session.commit()

    # 3. Emitir constancia -> acredita solo 3.0h y 1 actividad en snapshot JSON
    res_gen = await integration_env.client.post(
        "/api/certificates/generate",
        headers=integration_env.auth_headers("token-owner-cert"),
    )
    assert res_gen.status_code == status.HTTP_201_CREATED
    cert_data = res_gen.json()
    cert_id = cert_data["id_certificate"]
    assert cert_data["id_staff"] == staff_owner.id_staff
    assert cert_data["total_hours"] == 3.0
    assert cert_data["total_activities"] == 1
    assert cert_data["folio"].startswith("UFRO-DVT-")
    assert [a["activity_id"] for a in cert_data["activities"]] == ["cert-act-valid"]

    async with integration_env.session_maker() as session:
        cert_db = await session.scalar(
            select(Certificate).where(Certificate.id_certificate == cert_id)
        )
    assert cert_db is not None
    assert cert_db.cert_folio == cert_data["folio"]
    assert len(cert_db.cert_activities_snapshot) == 1

    # 4. Listados: /my-certificates (laborante) y / (coordinador)
    res_mine = await integration_env.client.get(
        "/api/certificates/my-certificates",
        headers=integration_env.auth_headers("token-owner-cert"),
    )
    assert res_mine.status_code == status.HTTP_200_OK
    assert [c["id_certificate"] for c in res_mine.json()] == [cert_id]

    res_mine_other = await integration_env.client.get(
        "/api/certificates/my-certificates",
        headers=integration_env.auth_headers("token-other-cert"),
    )
    assert res_mine_other.status_code == status.HTTP_200_OK
    assert res_mine_other.json() == []

    res_all_coord = await integration_env.client.get(
        "/api/certificates/",
        headers=integration_env.auth_headers("token-coord-cert"),
    )
    assert res_all_coord.status_code == status.HTTP_200_OK
    assert len(res_all_coord.json()) == 1
    assert res_all_coord.json()[0]["staff_rut"] == "20100200-3"
    assert res_all_coord.json()[0]["enrollment_number"] == "2022900"

    res_all_student = await integration_env.client.get(
        "/api/certificates/",
        headers=integration_env.auth_headers("token-owner-cert"),
    )
    assert res_all_student.status_code == status.HTTP_403_FORBIDDEN

    # 5. Descarga PDF y regla RN-05 (titular 200, coordinador 200, otro laborante 403, inexistente 404)
    res_dl_owner = await integration_env.client.get(
        f"/api/certificates/{cert_id}/download",
        headers=integration_env.auth_headers("token-owner-cert"),
    )
    assert res_dl_owner.status_code == status.HTTP_200_OK
    assert res_dl_owner.headers["content-type"] == "application/pdf"
    assert cert_data["folio"] in res_dl_owner.headers["content-disposition"]
    assert res_dl_owner.content.startswith(b"%PDF-")

    res_dl_coord = await integration_env.client.get(
        f"/api/certificates/{cert_id}/download",
        headers=integration_env.auth_headers("token-coord-cert"),
    )
    assert res_dl_coord.status_code == status.HTTP_200_OK
    assert res_dl_coord.content.startswith(b"%PDF-")

    res_dl_other = await integration_env.client.get(
        f"/api/certificates/{cert_id}/download",
        headers=integration_env.auth_headers("token-other-cert"),
    )
    assert res_dl_other.status_code == status.HTTP_403_FORBIDDEN
    assert "RN-05" in res_dl_other.json()["detail"]

    res_dl_missing = await integration_env.client.get(
        "/api/certificates/999999/download",
        headers=integration_env.auth_headers("token-coord-cert"),
    )
    assert res_dl_missing.status_code == status.HTTP_404_NOT_FOUND
    assert staff_other.id_staff != staff_owner.id_staff
