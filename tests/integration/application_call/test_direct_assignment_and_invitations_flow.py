"""Pruebas de integración para asignación directa de staff e invitaciones directas."""

import pytest
from fastapi import status
from sqlalchemy import select

from app.modules.application_call.models.activity_invitation_model import (
    ActivityInvitation,
    InvitationStatus,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.student_staff.models.student_staff_model import StaffStatus
from tests.integration.conftest import (
    IntegrationEnv,
    future_monday_window,
    seed_academic_catalog,
    seed_approved_student_staff,
    seed_coordinator,
)
from tests.integration.fakes import assert_has_valid_ics_attachment


@pytest.mark.anyio
async def test_staff_search_and_direct_assignment_against_real_db(
    integration_env: IntegrationEnv,
) -> None:
    """Valida filtros de /staff y asignación directa en PostgreSQL real."""
    async with integration_env.session_maker() as session:
        faculties, degrees = await seed_academic_catalog(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.direct@ufrontera.cl",
            token="token-coord-direct",
        )
        fica = next(f for f in faculties if f.faculty_alias == "FICA")
        staff_ok = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="direct.ok@ufromail.cl",
            rut="20777888-1",
            enrollment_number="2022050",
            token="token-direct-ok",
            name="Fernanda",
            lastname="Gutiérrez",
        )
        await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[2].id_degree,
            email="direct.other@ufromail.cl",
            rut="20888999-2",
            enrollment_number="2022051",
            token="token-direct-other",
            name="Gabriel",
            lastname="Ríos",
        )
        await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="direct.pending@ufromail.cl",
            rut="20999000-3",
            enrollment_number="2022052",
            token="token-direct-pending",
            name="Fernanda",
            lastname="Pendiente",
            status=StaffStatus.PENDING,
        )

    # 1. Buscar staff con filtros q, degree_id y faculty_id (excluye pendiente)
    res_search = await integration_env.client.get(
        f"/api/application-call/staff?q=Fernanda&degree_id={degrees[0].id_degree}"
        f"&faculty_id={fica.id_faculty}",
        headers=integration_env.auth_headers("token-coord-direct"),
    )
    assert res_search.status_code == status.HTTP_200_OK
    assert [item["id_staff"] for item in res_search.json()] == [staff_ok.id_staff]

    # 2. Crear actividad futura para asignación directa
    start_dt, end_dt, _, _ = future_monday_window(
        weeks_ahead=2, start_hour=10, duration_hours=2
    )
    res_act = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-direct"),
        json={
            "title": "Conversatorio Asignación Directa",
            "start_datetime": start_dt.isoformat(),
            "end_datetime": end_dt.isoformat(),
            "activity_type": "conversatorio",
        },
    )
    assert res_act.status_code == status.HTTP_201_CREATED
    activity_id = res_act.json()["id_activity"]

    # 3. Asignación directa y verificación de duplicado 409 + correo con .ics
    res_assign = await integration_env.client.post(
        f"/api/application-call/activities/{activity_id}/staff",
        headers=integration_env.auth_headers("token-coord-direct"),
        json={"staff_id": staff_ok.id_staff},
    )
    assert res_assign.status_code == status.HTTP_201_CREATED
    assert res_assign.json()["act_staff_id_activity"] == activity_id
    assert res_assign.json()["act_staff_id_staff"] == staff_ok.id_staff
    assert len(integration_env.email_sender.sent) == 1
    assert "direct.ok@ufromail.cl" in integration_env.email_sender.sent[0]["To"]
    assert_has_valid_ics_attachment(
        integration_env.email_sender.sent[0], "Conversatorio Asignación Directa"
    )

    res_dup = await integration_env.client.post(
        f"/api/application-call/activities/{activity_id}/staff",
        headers=integration_env.auth_headers("token-coord-direct"),
        json={"staff_id": staff_ok.id_staff},
    )
    assert res_dup.status_code == status.HTTP_409_CONFLICT


@pytest.mark.anyio
async def test_invitations_full_lifecycle_and_check_constraint(
    integration_env: IntegrationEnv,
) -> None:
    """Valida envío, rechazo con CheckConstraint, reenvío, aceptación y reactivación."""
    async with integration_env.session_maker() as session:
        _, degrees = await seed_academic_catalog(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.inv@ufrontera.cl",
            token="token-coord-inv",
        )
        staff_1 = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="inv1@ufromail.cl",
            rut="21111000-4",
            enrollment_number="2023100",
            token="token-inv-1",
            name="Ignacia",
            lastname="Pino",
        )
        staff_2 = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="inv2@ufromail.cl",
            rut="21222000-5",
            enrollment_number="2023101",
            token="token-inv-2",
            name="Jorge",
            lastname="Mora",
        )

    start_dt, end_dt, _, _ = future_monday_window(
        weeks_ahead=3, start_hour=9, duration_hours=3
    )
    res_act = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-inv"),
        json={
            "title": "Pasantía Campus",
            "start_datetime": start_dt.isoformat(),
            "end_datetime": end_dt.isoformat(),
            "activity_type": "pasantia",
        },
    )
    assert res_act.status_code == status.HTTP_201_CREATED
    activity_id = res_act.json()["id_activity"]

    # 1. Enviar invitación a staff_1 -> pendiente, responded_at None
    res_create = await integration_env.client.post(
        "/api/application-call/invitations/",
        headers=integration_env.auth_headers("token-coord-inv"),
        json={"activity_id": activity_id, "staff_ids": [staff_1.id_staff]},
    )
    assert res_create.status_code == status.HTTP_201_CREATED
    inv = res_create.json()[0]
    inv_id = inv["id_invitation"]
    assert inv["status"] == "pendiente"
    assert inv["responded_at"] is None
    assert len(integration_env.email_sender.sent) == 1

    # 2. Listar por laborante (/me) y por actividad (/activity/{id})
    res_me = await integration_env.client.get(
        "/api/application-call/invitations/me",
        headers=integration_env.auth_headers("token-inv-1"),
    )
    assert res_me.status_code == status.HTTP_200_OK
    assert [i["id_invitation"] for i in res_me.json()] == [inv_id]

    res_by_act = await integration_env.client.get(
        f"/api/application-call/invitations/activity/{activity_id}",
        headers=integration_env.auth_headers("token-coord-inv"),
    )
    assert res_by_act.status_code == status.HTTP_200_OK
    assert [i["id_invitation"] for i in res_by_act.json()] == [inv_id]

    # 3. Otro laborante no puede responder invitación ajena -> 403
    res_other = await integration_env.client.patch(
        f"/api/application-call/invitations/{inv_id}",
        headers=integration_env.auth_headers("token-inv-2"),
        json={"status": "aceptada"},
    )
    assert res_other.status_code == status.HTTP_403_FORBIDDEN

    # 4. Rechazar invitación -> cumple CheckConstraint (responded_at IS NOT NULL en BD)
    res_reject = await integration_env.client.patch(
        f"/api/application-call/invitations/{inv_id}",
        headers=integration_env.auth_headers("token-inv-1"),
        json={"status": "rechazada"},
    )
    assert res_reject.status_code == status.HTTP_200_OK
    assert res_reject.json()["status"] == "rechazada"
    assert res_reject.json()["responded_at"] is not None

    async with integration_env.session_maker() as session:
        rejected_db = await session.scalar(
            select(ActivityInvitation).where(ActivityInvitation.id_invitation == inv_id)
        )
    assert rejected_db is not None
    assert rejected_db.invitation_status == InvitationStatus.REJECTED
    assert rejected_db.invitation_responded_at is not None

    # 5. Reenviar reutiliza la fila y la vuelve a pendiente + responded_at None
    integration_env.email_sender.sent.clear()
    res_resend = await integration_env.client.post(
        "/api/application-call/invitations/",
        headers=integration_env.auth_headers("token-coord-inv"),
        json={"activity_id": activity_id, "staff_ids": [staff_1.id_staff]},
    )
    assert res_resend.status_code == status.HTTP_201_CREATED
    assert res_resend.json()[0]["id_invitation"] == inv_id
    assert res_resend.json()[0]["status"] == "pendiente"
    assert res_resend.json()[0]["responded_at"] is None
    assert len(integration_env.email_sender.sent) == 1

    # 6. Aceptar invitación -> crea fila en activity_staff y envía .ics
    integration_env.email_sender.sent.clear()
    res_accept = await integration_env.client.patch(
        f"/api/application-call/invitations/{inv_id}",
        headers=integration_env.auth_headers("token-inv-1"),
        json={"status": "aceptada"},
    )
    assert res_accept.status_code == status.HTTP_200_OK
    assert res_accept.json()["status"] == "aceptada"
    assert len(integration_env.email_sender.sent) == 1
    assert "inv1@ufromail.cl" in integration_env.email_sender.sent[0]["To"]
    assert_has_valid_ics_attachment(
        integration_env.email_sender.sent[0], "Pasantía Campus"
    )

    async with integration_env.session_maker() as session:
        inv_db = await session.scalar(
            select(ActivityInvitation).where(ActivityInvitation.id_invitation == inv_id)
        )
        part_db = await session.scalar(
            select(ActivityStaff).where(
                ActivityStaff.act_staff_id_activity == activity_id,
                ActivityStaff.act_staff_id_staff == staff_1.id_staff,
            )
        )
    assert inv_db is not None and inv_db.invitation_status == InvitationStatus.ACCEPTED
    assert part_db is not None and part_db.act_staff_attended is None

    # 7. Caso dedicado: reactivar participación previa dada de baja (attended=False -> None)
    async with integration_env.session_maker() as session:
        session.add(
            ActivityStaff(
                act_staff_id_activity=activity_id,
                act_staff_id_staff=staff_2.id_staff,
                act_staff_attended=False,
            )
        )
        await session.commit()

    res_inv_2 = await integration_env.client.post(
        "/api/application-call/invitations/",
        headers=integration_env.auth_headers("token-coord-inv"),
        json={"activity_id": activity_id, "staff_ids": [staff_2.id_staff]},
    )
    assert res_inv_2.status_code == status.HTTP_201_CREATED
    inv2_id = res_inv_2.json()[0]["id_invitation"]

    res_accept_2 = await integration_env.client.patch(
        f"/api/application-call/invitations/{inv2_id}",
        headers=integration_env.auth_headers("token-inv-2"),
        json={"status": "aceptada"},
    )
    assert res_accept_2.status_code == status.HTTP_200_OK

    async with integration_env.session_maker() as session:
        reactivated = await session.scalar(
            select(ActivityStaff).where(
                ActivityStaff.act_staff_id_activity == activity_id,
                ActivityStaff.act_staff_id_staff == staff_2.id_staff,
            )
        )
    assert reactivated is not None
    assert reactivated.act_staff_attended is None
