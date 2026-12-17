"""Pruebas de integración para convocatorias, filtro RN-01 y selección atómica."""

import pytest
from fastapi import status
from sqlalchemy import select

from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.application_call.models.application_call_model import (
    ApplicationCall,
    CallStatus,
)
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
    CallApplication,
)
from tests.integration.conftest import (
    IntegrationEnv,
    future_monday_window,
    seed_academic_catalog,
    seed_approved_student_staff,
    seed_coordinator,
)
from tests.integration.fakes import assert_has_valid_ics_attachment


@pytest.mark.anyio
async def test_application_call_rn01_filtering_and_atomic_selection_flow(
    integration_env: IntegrationEnv,
) -> None:
    """Valida apertura de convocatoria, filtro horario RN-01, postulación y selección atómica."""
    async with integration_env.session_maker() as session:
        _, degrees = await seed_academic_catalog(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.calls@ufrontera.cl",
            token="token-coord-calls",
        )
        # Misma carrera (FICA - Informática) para los 3 laborantes
        deg_info_id = degrees[0].id_degree
        await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=deg_info_id,
            email="busy.call@ufromail.cl",
            rut="20111222-3",
            enrollment_number="2022001",
            token="token-busy-call",
            name="Alicia",
            lastname="Ocupada",
        )
        staff_b = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=deg_info_id,
            email="free.b@ufromail.cl",
            rut="20222333-4",
            enrollment_number="2022002",
            token="token-free-b",
            name="Bastián",
            lastname="Libre",
        )
        staff_c = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=deg_info_id,
            email="free.c@ufromail.cl",
            rut="20333444-5",
            enrollment_number="2022003",
            token="token-free-c",
            name="Camila",
            lastname="Disponible",
        )
        # Laborante de otra facultad (FCAM) para validar segmentación
        deg_agro_id = degrees[2].id_degree
        await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=deg_agro_id,
            email="other.fac@ufromail.cl",
            rut="20444555-7",
            enrollment_number="2022004",
            token="token-other-fac",
            name="Esteban",
            lastname="Agro",
        )

    # Actividad futura en lunes 10:00-12:00
    start_dt, end_dt, req_year, req_semester = future_monday_window(
        weeks_ahead=2, start_hour=10, duration_hours=2
    )
    res_act = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-calls"),
        json={
            "title": "Charla Ingeniería Temuco",
            "description": "Actividad vocacional FICA",
            "location": "Liceo Camilo Henríquez",
            "start_datetime": start_dt.isoformat(),
            "end_datetime": end_dt.isoformat(),
            "activity_type": "charla",
            "activity_hourly_payment": 15000,
        },
    )
    assert res_act.status_code == status.HTTP_201_CREATED
    activity_id = res_act.json()["id_activity"]

    # Laborante A registra bloque lunes 09:30-11:30 en el mismo periodo (choca)
    res_sched = await integration_env.client.put(
        f"/api/student-staff/availability?year={req_year}&semester={req_semester}",
        headers=integration_env.auth_headers("token-busy-call"),
        json={
            "blocks": [
                {
                    "block_subject_name": "Bases de Datos",
                    "block_subject_code": "ICC302",
                    "block_weekday": 1,
                    "block_start_time": "09:30:00",
                    "block_end_time": "11:30:00",
                }
            ]
        },
    )
    assert res_sched.status_code == status.HTTP_200_OK

    # 1. Abrir convocatoria por degree_ids -> excluye a staff_busy y notifica solo a B y C
    res_call = await integration_env.client.post(
        "/api/application-call/",
        headers=integration_env.auth_headers("token-coord-calls"),
        json={"activity_id": activity_id, "degree_ids": [deg_info_id]},
    )
    assert res_call.status_code == status.HTTP_201_CREATED
    call_data = res_call.json()
    call_id = call_data["id_call"]
    assert call_data["call_status"] == "abierta"
    assert call_data["degree_ids"] == [deg_info_id]
    eligible_ids = {s["id_staff"] for s in call_data["eligible_staff"]}
    assert eligible_ids == {staff_b.id_staff, staff_c.id_staff}

    sent_emails = {msg["To"] for msg in integration_env.email_sender.sent}
    assert len(integration_env.email_sender.sent) == 2
    assert any("free.b@ufromail.cl" in to for to in sent_emails)
    assert any("free.c@ufromail.cl" in to for to in sent_emails)
    assert not any("busy.call@ufromail.cl" in to for to in sent_emails)

    # 2. /available oculta la convocatoria a A (choque) y a otra carrera; la muestra a B y C
    res_avail_busy = await integration_env.client.get(
        "/api/application-call/available",
        headers=integration_env.auth_headers("token-busy-call"),
    )
    assert res_avail_busy.status_code == status.HTTP_200_OK
    assert res_avail_busy.json() == []

    res_avail_other = await integration_env.client.get(
        "/api/application-call/available",
        headers=integration_env.auth_headers("token-other-fac"),
    )
    assert res_avail_other.status_code == status.HTTP_200_OK
    assert res_avail_other.json() == []

    res_avail_b = await integration_env.client.get(
        "/api/application-call/available",
        headers=integration_env.auth_headers("token-free-b"),
    )
    assert res_avail_b.status_code == status.HTTP_200_OK
    assert len(res_avail_b.json()) == 1
    assert res_avail_b.json()[0]["id_call"] == call_id
    assert res_avail_b.json()[0]["my_status"] is None

    # Segunda convocatoria sobre la misma actividad -> 409 (UniqueConstraint)
    res_dup_call = await integration_env.client.post(
        "/api/application-call/",
        headers=integration_env.auth_headers("token-coord-calls"),
        json={"activity_id": activity_id, "degree_ids": [deg_info_id]},
    )
    assert res_dup_call.status_code == status.HTTP_409_CONFLICT

    # Listado general de coordinador muestra la convocatoria abierta
    res_list_calls = await integration_env.client.get(
        "/api/application-call/",
        headers=integration_env.auth_headers("token-coord-calls"),
    )
    assert res_list_calls.status_code == status.HTTP_200_OK
    assert [c["id_call"] for c in res_list_calls.json()] == [call_id]

    # 3. Postulaciones: A falla con 409 (RN-01); otra facultad falla con 403; B y C aceptan con 201
    res_apply_other = await integration_env.client.post(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-other-fac"),
        json={"status": "aceptada"},
    )
    assert res_apply_other.status_code == status.HTTP_403_FORBIDDEN

    res_apply_busy = await integration_env.client.post(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-busy-call"),
        json={"status": "aceptada"},
    )
    assert res_apply_busy.status_code == status.HTTP_409_CONFLICT

    res_apply_b = await integration_env.client.post(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-free-b"),
        json={"status": "aceptada"},
    )
    assert res_apply_b.status_code == status.HTTP_201_CREATED
    app_b = res_apply_b.json()
    assert app_b["responded_at"] is not None
    assert app_b["status"] == "aceptada"

    res_apply_c = await integration_env.client.post(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-free-c"),
        json={"status": "aceptada"},
    )
    assert res_apply_c.status_code == status.HTTP_201_CREATED
    app_c = res_apply_c.json()

    # /available refleja my_status = 'aceptada' para B
    res_avail_b_after = await integration_env.client.get(
        "/api/application-call/available",
        headers=integration_env.auth_headers("token-free-b"),
    )
    assert res_avail_b_after.status_code == status.HTTP_200_OK
    assert res_avail_b_after.json()[0]["my_status"] == "aceptada"

    # 4. Conteos GROUP BY ENUM y orden cronológico de llegada
    res_get_call = await integration_env.client.get(
        f"/api/application-call/{call_id}",
        headers=integration_env.auth_headers("token-coord-calls"),
    )
    assert res_get_call.status_code == status.HTTP_200_OK
    assert res_get_call.json()["counts"] == {
        "aceptada": 2,
        "rechazada": 0,
        "seleccionada": 0,
        "en_espera": 0,
    }

    res_list_apps = await integration_env.client.get(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-coord-calls"),
    )
    assert res_list_apps.status_code == status.HTTP_200_OK
    assert [item["staff_id"] for item in res_list_apps.json()] == [
        staff_b.id_staff,
        staff_c.id_staff,
    ]

    # 5. Confirmar selección de B -> cierra convocatoria, crea activity_staff, C pasa a en_espera, envía .ics
    integration_env.email_sender.sent.clear()
    res_confirm = await integration_env.client.patch(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-coord-calls"),
        json={"selected_ids": [app_b["id_application"]]},
    )
    assert res_confirm.status_code == status.HTTP_200_OK
    confirm_data = res_confirm.json()
    assert confirm_data["call_status"] == "cerrada"
    assert confirm_data["counts"] == {
        "aceptada": 0,
        "rechazada": 0,
        "seleccionada": 1,
        "en_espera": 1,
    }

    # Verificar adjunto .ics válido en correo de asignación
    assert len(integration_env.email_sender.sent) == 1
    assigned_msg = integration_env.email_sender.sent[0]
    assert "free.b@ufromail.cl" in assigned_msg["To"]
    assert_has_valid_ics_attachment(assigned_msg, "Charla Ingeniería Temuco")

    # Verificar persistencia en PostgreSQL
    async with integration_env.session_maker() as session:
        call_db = await session.scalar(
            select(ApplicationCall).where(ApplicationCall.id_call == call_id)
        )
        app_b_db = await session.scalar(
            select(CallApplication).where(
                CallApplication.id_application == app_b["id_application"]
            )
        )
        app_c_db = await session.scalar(
            select(CallApplication).where(
                CallApplication.id_application == app_c["id_application"]
            )
        )
        participation_b = await session.scalar(
            select(ActivityStaff).where(
                ActivityStaff.act_staff_id_activity == activity_id,
                ActivityStaff.act_staff_id_staff == staff_b.id_staff,
            )
        )
    assert call_db is not None and call_db.call_status == CallStatus.CLOSED
    assert app_b_db is not None
    assert app_b_db.application_status == ApplicationStatus.SELECTED
    assert app_c_db is not None
    assert app_c_db.application_status == ApplicationStatus.WAITLISTED
    assert participation_b is not None

    # 6. /my-activities lista la actividad asignada para B
    res_my_acts = await integration_env.client.get(
        "/api/application-call/my-activities",
        headers=integration_env.auth_headers("token-free-b"),
    )
    assert res_my_acts.status_code == status.HTTP_200_OK
    assert len(res_my_acts.json()) == 1
    assert res_my_acts.json()[0]["activity_id"] == activity_id
    assert res_my_acts.json()[0]["call_status"] == "cerrada"
    assert res_my_acts.json()[0]["attended"] is None

    # 7. Promover a C desde lista de espera (en_espera -> seleccionada)
    integration_env.email_sender.sent.clear()
    res_promote_c = await integration_env.client.patch(
        f"/api/application-call/{call_id}/applications/{app_c['id_application']}",
        headers=integration_env.auth_headers("token-coord-calls"),
        json={"status": "seleccionada"},
    )
    assert res_promote_c.status_code == status.HTTP_200_OK
    assert res_promote_c.json()["status"] == "seleccionada"
    assert len(integration_env.email_sender.sent) == 1
    assert "free.c@ufromail.cl" in integration_env.email_sender.sent[0]["To"]
    assert_has_valid_ics_attachment(
        integration_env.email_sender.sent[0], "Charla Ingeniería Temuco"
    )

    async with integration_env.session_maker() as session:
        participation_c = await session.scalar(
            select(ActivityStaff).where(
                ActivityStaff.act_staff_id_activity == activity_id,
                ActivityStaff.act_staff_id_staff == staff_c.id_staff,
            )
        )
    assert participation_c is not None


@pytest.mark.anyio
async def test_application_call_faculty_expansion_creates_degree_links(
    integration_env: IntegrationEnv,
) -> None:
    """Valida expansión de faculty_ids -> application_call_degrees y elegibilidad real."""
    async with integration_env.session_maker() as session:
        faculties, degrees = await seed_academic_catalog(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.fac@ufrontera.cl",
            token="token-coord-fac",
        )
        fica = next(f for f in faculties if f.faculty_alias == "FICA")
        fica_degrees = [d for d in degrees if d.degree_id_faculty == fica.id_faculty]
        await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=fica_degrees[0].id_degree,
            email="est.fica1@ufromail.cl",
            rut="20555666-8",
            enrollment_number="2022010",
            token="token-fica-1",
        )
        await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=fica_degrees[1].id_degree,
            email="est.fica2@ufromail.cl",
            rut="20666777-9",
            enrollment_number="2022011",
            token="token-fica-2",
        )

    act_start, act_end, _, _ = future_monday_window(
        weeks_ahead=3, start_hour=15, duration_hours=2
    )
    res_act = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-fac"),
        json={
            "title": "Taller FICA",
            "start_datetime": act_start.isoformat(),
            "end_datetime": act_end.isoformat(),
            "activity_type": "taller_vocacional",
        },
    )
    assert res_act.status_code == status.HTTP_201_CREATED
    act_id = res_act.json()["id_activity"]

    res_call = await integration_env.client.post(
        "/api/application-call/",
        headers=integration_env.auth_headers("token-coord-fac"),
        json={"activity_id": act_id, "faculty_ids": [fica.id_faculty]},
    )
    assert res_call.status_code == status.HTTP_201_CREATED
    data = res_call.json()
    assert sorted(data["degree_ids"]) == sorted(d.id_degree for d in fica_degrees)
    assert len(data["eligible_staff"]) == 2
    assert len(integration_env.email_sender.sent) == 2
