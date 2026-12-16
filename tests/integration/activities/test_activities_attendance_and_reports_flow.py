"""Pruebas de integración para actividades, asistencia, reportes, expiración y sync Calendar."""

import io
import zipfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import openpyxl
import pytest
from fastapi import status
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import settings
from app.modules.activities.models.activity_model import Activity, ActivityStatus
from app.modules.activities.repositories.activity_repository import ActivityRepository
from app.modules.activities.services.activity_sync_service import ActivitySyncService
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.shared.calendar.services.calendar_sync_service import CalendarSyncService
from tests.integration.conftest import (
    IntegrationEnv,
    future_monday_window,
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
    start_dt, end_dt, _, _ = future_monday_window(
        weeks_ahead=2, start_hour=10, duration_hours=3
    )
    res_create = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-coord-act"),
        json={
            "title": "Feria Vocacional Temuco",
            "description": "Stand de ingeniería",
            "location": "Gimnasio Olímpico UFRO",
            "start_datetime": start_dt.isoformat(),
            "end_datetime": end_dt.isoformat(),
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
    new_start = start_dt + timedelta(days=1, hours=4)
    new_end = new_start + timedelta(hours=3)
    res_patch = await integration_env.client.patch(
        f"/api/activities/{activity_id}",
        headers=integration_env.auth_headers("token-coord-act"),
        json={
            "start_datetime": new_start.isoformat(),
            "end_datetime": new_end.isoformat(),
        },
    )
    assert res_patch.status_code == status.HTTP_200_OK
    patched_json = res_patch.json()
    assert datetime.fromisoformat(patched_json["start_datetime"]) == new_start
    assert datetime.fromisoformat(patched_json["end_datetime"]) == new_end
    assert len(integration_env.email_sender.sent) == 1
    assert "notif.staff@ufromail.cl" in integration_env.email_sender.sent[0]["To"]

    async with integration_env.session_maker() as session:
        updated_row = await session.scalar(
            select(Activity).where(Activity.id_activity == activity_id)
        )
    assert updated_row is not None
    assert updated_row.activity_start_datetime == new_start
    assert updated_row.activity_end_datetime == new_end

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

    # Exportación XLSX daily y sbl con rango explícito de fechas y validación de celdas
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
        ws = wb.active
        assert ws is not None
        assert ws.max_row == 2
        if export_type == "daily":
            assert ws.cell(2, 2).value == "Martín Reyes"
            assert ws.cell(2, 3).value == "2021200"
            assert ws.cell(2, 5).value == 3.0
            assert ws.cell(2, 6).value == 12000
            assert ws.cell(2, 7).value == 36000
        else:
            assert ws.cell(2, 1).value == "2021200"
            assert ws.cell(2, 4).value == 36000
            assert ws.cell(2, 5).value == 11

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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valida transición por expiración TIMESTAMPTZ, webhook HTTP y sync Calendar -> Postgres."""
    future_start, future_end, _, _ = future_monday_window(
        weeks_ahead=4, start_hour=9, duration_hours=2
    )
    ext1_start, ext1_end, _, _ = future_monday_window(
        weeks_ahead=6, start_hour=10, duration_hours=2
    )
    ext2_start = ext1_start + timedelta(days=1)
    ext2_end = ext1_end + timedelta(days=1)
    future_resched_start = future_start + timedelta(days=2, hours=5)
    future_resched_end = future_resched_start + timedelta(hours=2, minutes=30)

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
            activity_start_datetime=future_start,
            activity_end_datetime=future_end,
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

        # Verificar transición efectiva en BD antes de la sincronización posterior
        expired_row = await repo.get_by_id("evt-exp-past")
        future_row = await repo.get_by_id("evt-exp-future")
        assert expired_row is not None
        assert expired_row.activity_status == ActivityStatus.FINISHED
        assert future_row is not None
        assert future_row.activity_status == ActivityStatus.SCHEDULED

        # Reconciliación incremental vía webhook HTTP POST /api/calendar/notifications
        integration_env.calendar.incremental_events = [
            {
                "id": "ext-new-known",
                "status": "confirmed",
                "creator": {"email": "coord.secundario@ufrontera.cl"},
                "start": {"dateTime": ext1_start.isoformat()},
                "end": {"dateTime": ext1_end.isoformat()},
            },
            {
                "id": "ext-new-fallback",
                "status": "confirmed",
                "creator": {"email": "desconocido@externo.cl"},
                "start": {"dateTime": ext2_start.isoformat()},
                "end": {"dateTime": ext2_end.isoformat()},
            },
            {
                "id": "evt-exp-future",
                "status": "confirmed",
                "start": {"dateTime": future_resched_start.isoformat()},
                "end": {"dateTime": future_resched_end.isoformat()},
            },
            {
                "id": "evt-exp-past",
                "status": "cancelled",
            },
        ]

        sync_service = CalendarSyncService(session, integration_env.calendar)
        assert isinstance(sync_service.activity_sync_service, ActivitySyncService)

    monkeypatch.setattr(
        settings,
        "GOOGLE_CALENDAR_WEBHOOK_SECRET",
        SecretStr("integration-webhook-secret"),
    )
    res_webhook = await integration_env.client.post(
        "/api/calendar/notifications",
        headers={
            "X-Goog-Channel-ID": "chan-integration-1",
            "X-Goog-Channel-Token": "integration-webhook-secret",
            "X-Goog-Resource-State": "exists",
        },
    )
    assert res_webhook.status_code == status.HTTP_200_OK
    assert res_webhook.json()["status"] == "queued"

    async with integration_env.session_maker() as session:
        repo = ActivityRepository(session)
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
    assert act_updated.activity_start_datetime == future_resched_start
    assert act_cancelled is not None
    assert act_cancelled.activity_status == ActivityStatus.CANCELLED
    assert act_still_canc is not None
    assert act_still_canc.activity_status == ActivityStatus.CANCELLED
