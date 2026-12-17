"""Prueba de integración end-to-end del flujo transversal completo sobre PostgreSQL 18.

Recorre de extremo a extremo el ciclo de vida real sin mocks internos ni rutas ficticias:
1. Salud del sistema (/health) y verificación real de tokens/guards (/api/auth/verify).
2. Onboarding y aprobación de laborantes (/api/student-staff/*).
3. Creación de actividad (/api/activities/) y carga de disponibilidad (/availability).
4. Apertura de convocatoria, filtrado RN-01, postulación y selección atómica (/api/application-call/*).
5. Registro de asistencia real (None -> True) en /api/activities/{id}/attendance.
6. Liquidación mensual, exportación XLSX y KPIs (/api/reports/*).
7. Emisión y descarga PDF de constancia oficial (/api/certificates/*).
"""

import io
import zipfile

import openpyxl
import pytest
from fastapi import status

from tests.integration.conftest import (
    IntegrationEnv,
    future_monday_window,
    seed_academic_catalog,
    seed_base_roles,
    seed_coordinator,
)


@pytest.mark.anyio
async def test_full_lifecycle_workflow_integration(
    integration_env: IntegrationEnv,
) -> None:
    """Ejecuta el flujo operacional completo contra PostgreSQL 18 y Alembic reales."""
    async with integration_env.session_maker() as session:
        await seed_base_roles(session)
        _, degrees = await seed_academic_catalog(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.e2e@ufrontera.cl",
            name="Elena",
            lastname="Vidal",
            token="token-e2e-coord",
        )

    degree_id = degrees[0].id_degree

    integration_env.firebase.register(
        token="token-e2e-busy",
        email="laborante.choque@ufromail.cl",
        name="Lucas Paredes",
    )
    integration_env.firebase.register(
        token="token-e2e-free",
        email="laborante.libre@ufromail.cl",
        name="Martín Reyes",
    )

    # 1. Salud del sistema y verificación de identidad en BD real
    res_health = await integration_env.client.get("/health")
    assert res_health.status_code == status.HTTP_200_OK
    assert res_health.json()["status"] == "ok"

    for token, expected_role in (
        ("token-e2e-coord", "coordinador"),
        ("token-e2e-busy", "laborante"),
        ("token-e2e-free", "laborante"),
    ):
        res_verify = await integration_env.client.get(
            "/api/auth/verify",
            headers=integration_env.auth_headers(token),
        )
        assert res_verify.status_code == status.HTTP_200_OK
        assert res_verify.json()["role"] == expected_role

    # 2. Onboarding y aprobación de ambos laborantes
    res_prof_a = await integration_env.client.post(
        "/api/student-staff/profile",
        headers=integration_env.auth_headers("token-e2e-busy"),
        json={
            "rut": "19100100-1",
            "birth_date": "2001-03-10",
            "enrollment_number": "2021501",
            "id_degree": degree_id,
            "phone": "+56910001001",
        },
    )
    assert res_prof_a.status_code == status.HTTP_201_CREATED
    staff_a_id = res_prof_a.json()["id_staff"]

    res_prof_b = await integration_env.client.post(
        "/api/student-staff/profile",
        headers=integration_env.auth_headers("token-e2e-free"),
        json={
            "rut": "19200200-2",
            "birth_date": "2001-08-15",
            "enrollment_number": "2021502",
            "id_degree": degree_id,
            "phone": "+56910001002",
        },
    )
    assert res_prof_b.status_code == status.HTTP_201_CREATED
    staff_b_id = res_prof_b.json()["id_staff"]

    for staff_id in (staff_a_id, staff_b_id):
        res_app = await integration_env.client.patch(
            f"/api/student-staff/{staff_id}/status",
            headers=integration_env.auth_headers("token-e2e-coord"),
            json={"status": "aprobado"},
        )
        assert res_app.status_code == status.HTTP_200_OK
        assert res_app.json()["status"] == "aprobado"

    # 3. Creación de actividad futura en lunes (3.0h, 10.000 CLP/h)
    start_dt, end_dt, req_year, req_semester = future_monday_window(
        weeks_ahead=2, start_hour=10, duration_hours=3
    )
    report_month = start_dt.month
    report_year = start_dt.year

    res_act = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-e2e-coord"),
        json={
            "title": "Charla Vocacional Liceo Pablo Neruda",
            "description": "Actividad de difusión E2E",
            "location": "Temuco",
            "start_datetime": start_dt.isoformat(),
            "end_datetime": end_dt.isoformat(),
            "activity_type": "charla",
            "activity_hourly_payment": 10000,
        },
    )
    assert res_act.status_code == status.HTTP_201_CREATED
    activity_id = res_act.json()["id_activity"]

    # Laborante A carga horario con choque (lunes 09:00-11:30 en mismo periodo)
    res_sched = await integration_env.client.put(
        f"/api/student-staff/availability?year={req_year}&semester={req_semester}",
        headers=integration_env.auth_headers("token-e2e-busy"),
        json={
            "blocks": [
                {
                    "block_subject_name": "Ingeniería de Software",
                    "block_subject_code": "ICC752",
                    "block_weekday": 1,
                    "block_start_time": "09:00:00",
                    "block_end_time": "11:30:00",
                }
            ]
        },
    )
    assert res_sched.status_code == status.HTTP_200_OK

    # 4. Convocatoria, filtro RN-01, postulación y selección atómica de B
    res_call = await integration_env.client.post(
        "/api/application-call/",
        headers=integration_env.auth_headers("token-e2e-coord"),
        json={"activity_id": activity_id, "degree_ids": [degree_id]},
    )
    assert res_call.status_code == status.HTTP_201_CREATED
    call_id = res_call.json()["id_call"]
    assert [s["id_staff"] for s in res_call.json()["eligible_staff"]] == [staff_b_id]

    res_avail_a = await integration_env.client.get(
        "/api/application-call/available",
        headers=integration_env.auth_headers("token-e2e-busy"),
    )
    assert res_avail_a.status_code == status.HTTP_200_OK
    assert res_avail_a.json() == []

    res_avail_b = await integration_env.client.get(
        "/api/application-call/available",
        headers=integration_env.auth_headers("token-e2e-free"),
    )
    assert res_avail_b.status_code == status.HTTP_200_OK
    assert [c["id_call"] for c in res_avail_b.json()] == [call_id]

    res_apply_a = await integration_env.client.post(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-e2e-busy"),
        json={"status": "aceptada"},
    )
    assert res_apply_a.status_code == status.HTTP_409_CONFLICT

    res_apply_b = await integration_env.client.post(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-e2e-free"),
        json={"status": "aceptada"},
    )
    assert res_apply_b.status_code == status.HTTP_201_CREATED
    app_b_id = res_apply_b.json()["id_application"]

    res_confirm = await integration_env.client.patch(
        f"/api/application-call/{call_id}/applications",
        headers=integration_env.auth_headers("token-e2e-coord"),
        json={"selected_ids": [app_b_id]},
    )
    assert res_confirm.status_code == status.HTTP_200_OK
    assert res_confirm.json()["call_status"] == "cerrada"
    assert res_confirm.json()["counts"]["seleccionada"] == 1

    # 5. Asistencia: comprobar transición real desde None -> True
    res_att_initial = await integration_env.client.get(
        f"/api/activities/{activity_id}/attendance",
        headers=integration_env.auth_headers("token-e2e-coord"),
    )
    assert res_att_initial.status_code == status.HTTP_200_OK
    assert res_att_initial.json()["total_attended"] == 0
    assert res_att_initial.json()["items"][0]["attended"] is None

    res_att_patch = await integration_env.client.patch(
        f"/api/activities/{activity_id}/attendance",
        headers=integration_env.auth_headers("token-e2e-coord"),
        json={"items": [{"id_staff": staff_b_id, "attended": True}]},
    )
    assert res_att_patch.status_code == status.HTTP_200_OK
    assert res_att_patch.json()["total_attended"] == 1
    assert res_att_patch.json()["items"][0]["hours_worked"] == 3.0

    # 6. Reportes de pago JSON, XLSX en streaming y KPIs del laborante
    res_pay = await integration_env.client.get(
        f"/api/reports/payments?month={report_month}&year={report_year}",
        headers=integration_env.auth_headers("token-e2e-coord"),
    )
    assert res_pay.status_code == status.HTTP_200_OK
    pay_data = res_pay.json()
    assert pay_data["total_staff"] == 1
    assert pay_data["total_hours"] == 3.0
    assert pay_data["total_payment_clp"] == 30000

    res_export = await integration_env.client.get(
        f"/api/reports/payments/export?month={report_month}&year={report_year}&export_type=daily",
        headers=integration_env.auth_headers("token-e2e-coord"),
    )
    assert res_export.status_code == status.HTTP_200_OK
    expected_filename = f"planilla_pagos_detalle_{report_year}_{report_month:02d}.xlsx"
    assert (
        f'attachment; filename="{expected_filename}"'
        in res_export.headers["content-disposition"]
    )
    xlsx_stream = io.BytesIO(res_export.content)
    assert zipfile.is_zipfile(xlsx_stream)
    wb = openpyxl.load_workbook(xlsx_stream)
    ws = wb.active
    assert ws is not None
    assert ws.max_row == 2
    assert ws.cell(2, 2).value == "Martín Reyes"
    assert ws.cell(2, 3).value == "2021502"
    assert ws.cell(2, 5).value == 3.0
    assert ws.cell(2, 6).value == 10000
    assert ws.cell(2, 7).value == 30000

    res_kpis = await integration_env.client.get(
        f"/api/reports/my-kpis?month={report_month}&year={report_year}",
        headers=integration_env.auth_headers("token-e2e-free"),
    )
    assert res_kpis.status_code == status.HTTP_200_OK
    assert res_kpis.json()["current"] == {
        "activities_attended": 1,
        "total_hours": 3.0,
        "total_payment_clp": 30000,
    }

    # 7. Emisión y descarga PDF de constancia oficial
    res_cert = await integration_env.client.post(
        "/api/certificates/generate",
        headers=integration_env.auth_headers("token-e2e-free"),
    )
    assert res_cert.status_code == status.HTTP_201_CREATED
    cert_id = res_cert.json()["id_certificate"]
    assert res_cert.json()["total_hours"] == 3.0
    assert res_cert.json()["total_activities"] == 1

    res_pdf = await integration_env.client.get(
        f"/api/certificates/{cert_id}/download",
        headers=integration_env.auth_headers("token-e2e-free"),
    )
    assert res_pdf.status_code == status.HTTP_200_OK
    assert res_pdf.headers["content-type"] == "application/pdf"
    assert res_pdf.content.startswith(b"%PDF-")
