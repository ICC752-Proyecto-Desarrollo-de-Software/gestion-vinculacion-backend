"""Pruebas de integración para actividades, asistencia, reportes, expiración y sync Calendar."""

import io
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

import openpyxl
import pytest
from fastapi import status
from sqlalchemy import select

from app.modules.activities.models.activity_model import Activity, ActivityStatus
from app.modules.activities.repositories.activity_repository import ActivityRepository
from app.modules.activities.services.activity_sync_service import ActivitySyncService
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.shared.calendar.services.calendar_sync_service import CalendarSyncService
from tests.integration.conftest import (
    IntegrationEnv,
    seed_academic_catalog,
    seed_approved_student_staff,
    seed_coordinator,
)

SANTIAGO_TZ = ZoneInfo("America/Santiago")


@pytest.mark.anyio
async def test_activities_crud_reschedule_notification_and_cancellation(
    integration_env: IntegrationEnv,
) -> None:
    """Valida CRUD de actividades, reprogramación con correo real y cancelación lógica."""
    async with integration_env.session_maker() as session:
        _, degrees = await seed_academic_catalog(session)
        coord = await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.act@ufrontera.cl",
            token="token-coord-act",
        )
        staff = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="notif.staff@ufromail.cl",
            rut="19444555-6",
            enrollment_number="2021090",
            token="token-notif-staff",
            name="Javiera",
            lastname="Campos",
        )

    # 1. Crear actividad futura
    res_create = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-act"),
        json={
            "title": "Feria Vocacional Temuco",
            "description": "Stand de ingeniería",
            "location": "Gimnasio Olímpico UFRO",
            "start_datetime": "2027-06-15T10:00:00-04:00",
            "end_datetime": "2027-06-15T13:00:00-04:00",
            "activity_type": "feria",
            "activity_hourly_payment": 15000,
        },
    )
    assert res_create.status_code == status.HTTP_201_CREATED
    created = res_create.json()
    activity_id = created["id_activity"]
    assert created["id_coordinator"] == coord.id_coordinator
    assert created["activity_status"] == "programada"
    assert created["title"] == "Feria Vocacional Temuco"

    # 2. Listar y consultar detalle combinando PostgreSQL + FakeCalendarService
    res_list = await integration_env.client.get(
        "/api/activities/?activity_type=feria&activity_status=programada",
        headers=integration_env.auth_headers("token-notif-staff"),
    )
    assert res_list.status_code == status.HTTP_200_OK
    assert res_list.json()["total_count"] == 1
    assert res_list.json()["items"][0]["id_activity"] == activity_id

    res_detail = await integration_env.client.get(
        f"/api/activities/{activity_id}",
        headers=integration_env.auth_headers("token-notif-staff"),
    )
    assert res_detail.status_code == status.HTTP_200_OK
    assert res_detail.json()["location"] == "Gimnasio Olímpico UFRO"

    # Asignar laborante en BD para probar notificación de reprogramación y cancelación
    async with integration_env.session_maker() as session:
        session.add(
            ActivityStaff(
                act_staff_id_activity=activity_id,
                act_staff_id_staff=staff.id_staff,
            )
        )
        await session.commit()

    # 3. Reprogramar fecha -> actualiza BD/Calendar y dispara correo real
    res_patch = await integration_env.client.patch(
        f"/api/activities/{activity_id}",
        headers=integration_env.auth_headers("token-coord-act"),
        json={
            "start_datetime": "2027-06-16T14:00:00-04:00",
            "end_datetime": "2027-06-16T17:00:00-04:00",
        },
    )
    assert res_patch.status_code == status.HTTP_200_OK
    assert len(integration_env.email_sender.sent) == 1
    assert "notif.staff@ufromail.cl" in integration_env.email_sender.sent[0]["To"]

    # 4. Cancelar actividad -> marca cancelada en BD y notifica al asignado
    integration_env.email_sender.sent.clear()
    res_cancel = await integration_env.client.delete(
        f"/api/activities/{activity_id}",
        headers=integration_env.auth_headers("token-coord-act"),
    )
    assert res_cancel.status_code == status.HTTP_200_OK
    assert len(integration_env.email_sender.sent) == 1

    async with integration_env.session_maker() as session:
        cancelled_row = await session.scalar(
            select(Activity).where(Activity.id_activity == activity_id)
        )
    assert cancelled_row is not None
    assert cancelled_row.activity_status == ActivityStatus.CANCELLED


@pytest.mark.anyio
async def test_attendance_atomic_rollback_and_payment_reports_kpis(
    integration_env: IntegrationEnv,
) -> None:
    """Valida asistencia, rollback atómico ante error 400, reportes XLSX y KPIs desde SQL real."""
    async with integration_env.session_maker() as session:
        _, degrees = await seed_academic_catalog(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.rep@ufrontera.cl",
            token="token-coord-rep",
        )
        staff_yes = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="asiste@ufromail.cl",
            rut="19555666-7",
            enrollment_number="2021200",
            token="token-asiste",
            name="Martín",
            lastname="Reyes",
        )
        staff_no = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[1].id_degree,
            email="ausente@ufromail.cl",
            rut="19777888-9",
            enrollment_number="2021201",
            token="token-ausente",
            name="Sofía",
            lastname="Núñez",
        )

    # Crear 2 actividades en noviembre 2026 y 1 en diciembre 2026
    res_act_nov = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-rep"),
        json={
            "title": "Charla Noviembre",
            "start_datetime": "2026-11-10T10:00:00-03:00",
            "end_datetime": "2026-11-10T13:00:00-03:00",
            "activity_type": "charla",
            "activity_hourly_payment": 12000,
        },
    )
    assert res_act_nov.status_code == status.HTTP_201_CREATED
    act_nov_id = res_act_nov.json()["id_activity"]

    res_act_nov_canc = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-rep"),
        json={
            "title": "Charla Cancelada Noviembre",
            "start_datetime": "2026-11-12T10:00:00-03:00",
            "end_datetime": "2026-11-12T12:00:00-03:00",
            "activity_type": "charla",
            "activity_hourly_payment": 10000,
        },
    )
    assert res_act_nov_canc.status_code == status.HTTP_201_CREATED
    act_nov_canc_id = res_act_nov_canc.json()["id_activity"]

    res_act_dec = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-rep"),
        json={
            "title": "Taller Diciembre",
            "start_datetime": "2026-12-03T15:00:00-03:00",
            "end_datetime": "2026-12-03T17:00:00-03:00",
            "activity_type": "taller_vocacional",
            "activity_hourly_payment": 15000,
        },
    )
    assert res_act_dec.status_code == status.HTTP_201_CREATED
    act_dec_id = res_act_dec.json()["id_activity"]

    async with integration_env.session_maker() as session:
        session.add_all(
            [
                ActivityStaff(
                    act_staff_id_activity=act_nov_id,
                    act_staff_id_staff=staff_yes.id_staff,
                ),
                ActivityStaff(
                    act_staff_id_activity=act_nov_id,
                    act_staff_id_staff=staff_no.id_staff,
                ),
                ActivityStaff(
                    act_staff_id_activity=act_nov_canc_id,
                    act_staff_id_staff=staff_yes.id_staff,
                    act_staff_attended=True,
                ),
                ActivityStaff(
                    act_staff_id_activity=act_dec_id,
                    act_staff_id_staff=staff_yes.id_staff,
                    act_staff_attended=True,
                ),
            ]
        )
        await session.commit()

    # Cancelar la segunda actividad de noviembre (no debe sumar en pagos ni KPIs)
    res_cancel_nov = await integration_env.client.delete(
        f"/api/activities/{act_nov_canc_id}",
        headers=integration_env.auth_headers("token-coord-rep"),
    )
    assert res_cancel_nov.status_code == status.HTTP_200_OK

    # Rollback atómico: incluir un id_staff no asignado debe devolver 400 y NO persistir nada
    res_bad_batch = await integration_env.client.patch(
        f"/api/activities/{act_nov_id}/attendance",
        headers=integration_env.auth_headers("token-coord-rep"),
        json={
            "items": [
                {"id_staff": staff_yes.id_staff, "attended": True},
                {"id_staff": 99999, "attended": True},
            ]
        },
    )
    assert res_bad_batch.status_code == status.HTTP_400_BAD_REQUEST

    res_att_before = await integration_env.client.get(
        f"/api/activities/{act_nov_id}/attendance",
        headers=integration_env.auth_headers("token-coord-rep"),
    )
    assert res_att_before.status_code == status.HTTP_200_OK
    assert res_att_before.json()["total_attended"] == 0
    assert all(item["attended"] is None for item in res_att_before.json()["items"])

    # Registrar asistencia válida (3.0h para staff_yes, False para staff_no)
    res_att_ok = await integration_env.client.patch(
        f"/api/activities/{act_nov_id}/attendance",
        headers=integration_env.auth_headers("token-coord-rep"),
        json={
            "items": [
                {"id_staff": staff_yes.id_staff, "attended": True},
                {"id_staff": staff_no.id_staff, "attended": False},
            ]
        },
    )
    assert res_att_ok.status_code == status.HTTP_200_OK
    assert res_att_ok.json()["total_attended"] == 1

    res_att_get = await integration_env.client.get(
        f"/api/activities/{act_nov_id}/attendance",
        headers=integration_env.auth_headers("token-coord-rep"),
    )
    assert res_att_get.status_code == status.HTTP_200_OK
    att_by_staff = {item["id_staff"]: item for item in res_att_get.json()["items"]}
    assert att_by_staff[staff_yes.id_staff]["hours_worked"] == 3.0
    assert att_by_staff[staff_no.id_staff]["hours_worked"] == 0.0

    # Previsualización de pagos de noviembre 2026 (3h * 12.000 = 36.000 CLP; excluye cancelada y ausente)
    res_pay = await integration_env.client.get(
        "/api/reports/payments?month=11&year=2026",
        headers=integration_env.auth_headers("token-coord-rep"),
    )
    assert res_pay.status_code == status.HTTP_200_OK
    pay_data = res_pay.json()
    assert pay_data["total_staff"] == 1
    assert pay_data["total_hours"] == 3.0
    assert pay_data["total_payment_clp"] == 36000
    assert pay_data["items"][0]["enrollment_number"] == "2021200"

    # Exportación XLSX daily y sbl con rango explícito de fechas
    for export_type, expected_file in (
        ("daily", "planilla_pagos_detalle_2026_11.xlsx"),
        ("sbl", "planilla_sbl_consolidada_2026_11.xlsx"),
    ):
        res_xlsx = await integration_env.client.get(
            f"/api/reports/payments/export?month=11&year=2026&export_type={export_type}"
            "&start_date=2026-11-01&end_date=2026-11-30",
            headers=integration_env.auth_headers("token-coord-rep"),
        )
        assert res_xlsx.status_code == status.HTTP_200_OK
        assert expected_file in res_xlsx.headers["content-disposition"]
        xlsx_bytes = io.BytesIO(res_xlsx.content)
        assert zipfile.is_zipfile(xlsx_bytes)
        wb = openpyxl.load_workbook(xlsx_bytes)
        assert wb.active is not None
        assert wb.active.max_row >= 2

    # KPIs personales de diciembre 2026 (actual = 2h/30000; previo = nov 3h/36000)
    res_kpis = await integration_env.client.get(
        "/api/reports/my-kpis?month=12&year=2026",
        headers=integration_env.auth_headers("token-asiste"),
    )
    assert res_kpis.status_code == status.HTTP_200_OK
    kpis = res_kpis.json()
    assert kpis["current"] == {
        "activities_attended": 1,
        "total_hours": 2.0,
        "total_payment_clp": 30000,
    }
    assert kpis["previous"] == {
        "activities_attended": 1,
        "total_hours": 3.0,
        "total_payment_clp": 36000,
    }


@pytest.mark.anyio
async def test_activity_expiration_and_calendar_sync_against_real_db(
    integration_env: IntegrationEnv,
) -> None:
    """Valida transición por expiración TIMESTAMPTZ y reconciliación Calendar -> Postgres."""
    async with integration_env.session_maker() as session:
        coord_primary = await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.primario@ufrontera.cl",
            token="token-coord-prim",
        )
        coord_secondary = await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.secundario@ufrontera.cl",
            token="token-coord-sec",
        )

        # Sembrar actividades para expiración y actualización
        past_act = Activity(
            id_activity="evt-exp-past",
            activity_start_datetime=datetime(2026, 10, 1, 9, 0, tzinfo=SANTIAGO_TZ),
            activity_end_datetime=datetime(2026, 10, 1, 11, 0, tzinfo=SANTIAGO_TZ),
            activity_type="charla",
            activity_status=ActivityStatus.SCHEDULED,
            activity_id_coordinator=coord_primary.id_coordinator,
        )
        future_act = Activity(
            id_activity="evt-exp-future",
            activity_start_datetime=datetime(2027, 8, 1, 9, 0, tzinfo=SANTIAGO_TZ),
            activity_end_datetime=datetime(2027, 8, 1, 11, 0, tzinfo=SANTIAGO_TZ),
            activity_type="charla",
            activity_status=ActivityStatus.SCHEDULED,
            activity_id_coordinator=coord_primary.id_coordinator,
        )
        canc_act = Activity(
            id_activity="evt-exp-cancelled",
            activity_start_datetime=datetime(2026, 10, 1, 9, 0, tzinfo=SANTIAGO_TZ),
            activity_end_datetime=datetime(2026, 10, 1, 11, 0, tzinfo=SANTIAGO_TZ),
            activity_type="charla",
            activity_status=ActivityStatus.CANCELLED,
            activity_id_coordinator=coord_primary.id_coordinator,
        )
        session.add_all([past_act, future_act, canc_act])
        await session.commit()

        repo = ActivityRepository(session)
        updated_count = await repo.update_expired_activities_status(
            now=datetime(2026, 12, 16, 12, 0, tzinfo=SANTIAGO_TZ)
        )
        assert updated_count == 1

        # Reconciliación incremental vía CalendarSyncService -> ActivitySyncService
        integration_env.calendar.incremental_events = [
            {
                "id": "ext-new-known",
                "status": "confirmed",
                "creator": {"email": "coord.secundario@ufrontera.cl"},
                "start": {"dateTime": "2027-09-01T10:00:00-04:00"},
                "end": {"dateTime": "2027-09-01T12:00:00-04:00"},
            },
            {
                "id": "ext-new-fallback",
                "status": "confirmed",
                "creator": {"email": "desconocido@externo.cl"},
                "start": {"dateTime": "2027-09-02T10:00:00-04:00"},
                "end": {"dateTime": "2027-09-02T12:00:00-04:00"},
            },
            {
                "id": "evt-exp-future",
                "status": "confirmed",
                "start": {"dateTime": "2027-08-05T14:00:00-04:00"},
                "end": {"dateTime": "2027-08-05T16:30:00-04:00"},
            },
            {
                "id": "evt-exp-past",
                "status": "cancelled",
            },
        ]

        sync_service = CalendarSyncService(session, integration_env.calendar)
        assert isinstance(sync_service.activity_sync_service, ActivitySyncService)
        next_token = await sync_service.process_notification()
        assert next_token == "fake-sync-token-1"

        act_known = await repo.get_by_id("ext-new-known")
        act_fallback = await repo.get_by_id("ext-new-fallback")
        act_updated = await repo.get_by_id("evt-exp-future")
        act_cancelled = await repo.get_by_id("evt-exp-past")
        act_still_canc = await repo.get_by_id("evt-exp-cancelled")

        assert act_known is not None
        assert act_known.activity_id_coordinator == coord_secondary.id_coordinator
        assert act_fallback is not None
        assert act_fallback.activity_id_coordinator == coord_primary.id_coordinator
        assert act_updated is not None
        assert act_updated.activity_start_datetime == datetime(
            2027, 8, 5, 14, 0, tzinfo=SANTIAGO_TZ
        )
        assert act_cancelled is not None
        assert act_cancelled.activity_status == ActivityStatus.CANCELLED
        assert act_still_canc is not None
        assert act_still_canc.activity_status == ActivityStatus.CANCELLED
