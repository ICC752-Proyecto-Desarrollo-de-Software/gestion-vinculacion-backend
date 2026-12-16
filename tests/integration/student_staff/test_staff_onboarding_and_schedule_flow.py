"""Pruebas de integración para catálogo académico, onboarding de laborantes y horarios."""

import io

import openpyxl
import pytest
from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.modules.student_staff.models.academic_schedule_model import AcademicSchedule
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from tests.integration.conftest import (
    IntegrationEnv,
    future_monday_window,
    seed_academic_catalog,
    seed_approved_student_staff,
    seed_base_roles,
    seed_coordinator,
)


@pytest.mark.anyio
async def test_academic_catalog_endpoints_against_real_db(
    integration_env: IntegrationEnv,
) -> None:
    """Valida GET /api/academic/faculties y /degrees con filtro y 404 real."""
    async with integration_env.session_maker() as session:
        faculties, degrees = await seed_academic_catalog(session)

    fica = next(f for f in faculties if f.faculty_alias == "FICA")

    res_fac = await integration_env.client.get("/api/academic/faculties")
    assert res_fac.status_code == status.HTTP_200_OK
    fac_data = res_fac.json()
    assert len(fac_data) == 2
    assert {f["faculty_alias"] for f in fac_data} == {"FICA", "FCAM"}

    res_deg_all = await integration_env.client.get("/api/academic/degrees")
    assert res_deg_all.status_code == status.HTTP_200_OK
    assert len(res_deg_all.json()) == len(degrees)

    res_deg_fica = await integration_env.client.get(
        f"/api/academic/degrees?faculty_id={fica.id_faculty}"
    )
    assert res_deg_fica.status_code == status.HTTP_200_OK
    assert len(res_deg_fica.json()) == 2
    assert all(d["id_faculty"] == fica.id_faculty for d in res_deg_fica.json())

    res_deg_missing = await integration_env.client.get(
        "/api/academic/degrees?faculty_id=9999"
    )
    assert res_deg_missing.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.anyio
async def test_staff_profile_onboarding_uniqueness_and_approval_flow(
    integration_env: IntegrationEnv,
) -> None:
    """Valida onboarding completo: sin_perfil -> perfil pendiente -> colisiones 409 -> aprobado."""
    async with integration_env.session_maker() as session:
        await seed_base_roles(session)
        _, degrees = await seed_academic_catalog(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.staff@ufrontera.cl",
            token="token-coord-staff",
        )

    degree_id = degrees[0].id_degree

    integration_env.firebase.register(
        token="token-laborante-1",
        email="matias.silva@ufromail.cl",
        name="Matías Silva",
    )
    integration_env.firebase.register(
        token="token-laborante-2",
        email="camila.rojas@ufromail.cl",
        name="Camila Rojas",
    )

    # 1. Antes de registrar perfil -> status 'sin_perfil'
    res_me_before = await integration_env.client.get(
        "/api/student-staff/me",
        headers=integration_env.auth_headers("token-laborante-1"),
    )
    assert res_me_before.status_code == status.HTTP_200_OK
    assert res_me_before.json()["status"] == "sin_perfil"

    # 2. Registro de perfil -> 201 pendiente
    res_create = await integration_env.client.post(
        "/api/student-staff/profile",
        headers=integration_env.auth_headers("token-laborante-1"),
        json={
            "rut": "20444555-6",
            "birth_date": "2002-04-12",
            "enrollment_number": "20221001",
            "id_degree": degree_id,
            "phone": "+56987654321",
        },
    )
    assert res_create.status_code == status.HTTP_201_CREATED
    created = res_create.json()
    staff_id = created["id_staff"]
    assert created["status"] == "pendiente"
    assert created["rut"] == "20444555-6"
    assert created["degree"]["id_degree"] == degree_id

    # 3. Colisiones reales 409 (mismo usuario, mismo RUT, misma matrícula)
    res_dup_user = await integration_env.client.post(
        "/api/student-staff/profile",
        headers=integration_env.auth_headers("token-laborante-1"),
        json={
            "rut": "20999888-1",
            "birth_date": "2002-04-12",
            "enrollment_number": "20229999",
            "id_degree": degree_id,
        },
    )
    assert res_dup_user.status_code == status.HTTP_409_CONFLICT

    res_dup_rut = await integration_env.client.post(
        "/api/student-staff/profile",
        headers=integration_env.auth_headers("token-laborante-2"),
        json={
            "rut": "20444555-6",
            "birth_date": "2003-01-20",
            "enrollment_number": "20230002",
            "id_degree": degree_id,
        },
    )
    assert res_dup_rut.status_code == status.HTTP_409_CONFLICT

    res_dup_enr = await integration_env.client.post(
        "/api/student-staff/profile",
        headers=integration_env.auth_headers("token-laborante-2"),
        json={
            "rut": "21111222-3",
            "birth_date": "2003-01-20",
            "enrollment_number": "20221001",
            "id_degree": degree_id,
        },
    )
    assert res_dup_enr.status_code == status.HTTP_409_CONFLICT

    # 4. Coordinador lista pendientes y aprueba
    res_list_pending = await integration_env.client.get(
        "/api/student-staff/?status=pendiente",
        headers=integration_env.auth_headers("token-coord-staff"),
    )
    assert res_list_pending.status_code == status.HTTP_200_OK
    assert [item["id_staff"] for item in res_list_pending.json()] == [staff_id]

    res_approve = await integration_env.client.patch(
        f"/api/student-staff/{staff_id}/status",
        headers=integration_env.auth_headers("token-coord-staff"),
        json={"status": "aprobado"},
    )
    assert res_approve.status_code == status.HTTP_200_OK
    assert res_approve.json()["status"] == "aprobado"

    # Verificar persistencia real en BD y endpoint /me
    async with integration_env.session_maker() as session:
        staff_db = await session.scalar(
            select(StudentStaff).where(StudentStaff.id_staff == staff_id)
        )
    assert staff_db is not None
    assert staff_db.staff_status == StaffStatus.APPROVED

    res_me_after = await integration_env.client.get(
        "/api/student-staff/me",
        headers=integration_env.auth_headers("token-laborante-1"),
    )
    assert res_me_after.status_code == status.HTTP_200_OK
    assert res_me_after.json()["status"] == "aprobado"


@pytest.mark.anyio
async def test_schedule_crud_comments_and_batch_availability_check(
    integration_env: IntegrationEnv,
) -> None:
    """Valida persistencia de bloques horarios, comentarios y detección de traslapes en lote."""
    async with integration_env.session_maker() as session:
        _, degrees = await seed_academic_catalog(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.sched@ufrontera.cl",
            token="token-coord-sched",
        )
        staff_busy = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="busy.staff@ufromail.cl",
            rut="19111222-3",
            enrollment_number="2021010",
            token="token-busy",
            name="Lucía",
            lastname="Ocupada",
        )
        staff_free = await seed_approved_student_staff(
            session,
            integration_env.firebase,
            degree_id=degrees[0].id_degree,
            email="free.staff@ufromail.cl",
            rut="19333444-5",
            enrollment_number="2021011",
            token="token-free",
            name="Tomás",
            lastname="Disponible",
        )

    start_dt, end_dt, req_year, req_semester = future_monday_window(
        weeks_ahead=2, start_hour=10, duration_hours=2
    )

    # 1. Laborante ocupado registra bloque lunes (weekday=1) 09:00-11:00
    res_put = await integration_env.client.put(
        f"/api/student-staff/availability?year={req_year}&semester={req_semester}",
        headers=integration_env.auth_headers("token-busy"),
        json={
            "schedule_comments": "Solo mañanas libres los martes",
            "blocks": [
                {
                    "block_subject_name": "Arquitectura de Software",
                    "block_subject_code": "ICC700",
                    "block_weekday": 1,
                    "block_start_time": "09:00:00",
                    "block_end_time": "11:00:00",
                }
            ],
        },
    )
    assert res_put.status_code == status.HTTP_200_OK
    sched = res_put.json()
    assert len(sched["class_blocks"]) == 1
    assert sched["schedule_comments"] == "Solo mañanas libres los martes"

    # 2. Actualizar y luego eliminar comentario
    res_patch_comment = await integration_env.client.patch(
        f"/api/student-staff/availability/comment?year={req_year}&semester={req_semester}",
        headers=integration_env.auth_headers("token-busy"),
        json={"schedule_comments": "Actualizado desde integración"},
    )
    assert res_patch_comment.status_code == status.HTTP_200_OK
    assert (
        res_patch_comment.json()["schedule_comments"] == "Actualizado desde integración"
    )

    res_del_comment = await integration_env.client.delete(
        f"/api/student-staff/availability/comment?year={req_year}&semester={req_semester}",
        headers=integration_env.auth_headers("token-busy"),
    )
    assert res_del_comment.status_code == status.HTTP_200_OK
    assert res_del_comment.json()["schedule_comments"] is None

    # 3. Consulta individual y por coordinador
    res_get_mine = await integration_env.client.get(
        f"/api/student-staff/availability?year={req_year}&semester={req_semester}",
        headers=integration_env.auth_headers("token-busy"),
    )
    assert res_get_mine.status_code == status.HTTP_200_OK
    assert len(res_get_mine.json()["class_blocks"]) == 1

    res_coord_view = await integration_env.client.get(
        f"/api/student-staff/availability/staff/{staff_busy.id_staff}"
        f"?year={req_year}&semester={req_semester}",
        headers=integration_env.auth_headers("token-coord-sched"),
    )
    assert res_coord_view.status_code == status.HTTP_200_OK
    assert res_coord_view.json()["schedule_id_staff"] == staff_busy.id_staff

    # 4. Verificación masiva en lunes futuro 10:00-12:00
    res_check = await integration_env.client.post(
        "/api/student-staff/availability/check",
        headers=integration_env.auth_headers("token-coord-sched"),
        json={
            "start_datetime": start_dt.isoformat(),
            "end_datetime": end_dt.isoformat(),
            "staff_ids": [staff_busy.id_staff, staff_free.id_staff],
        },
    )
    assert res_check.status_code == status.HTTP_200_OK
    by_id = {r["id_staff"]: r for r in res_check.json()["results"]}
    assert by_id[staff_busy.id_staff]["has_schedule"] is True
    assert by_id[staff_busy.id_staff]["is_busy"] is True
    assert len(by_id[staff_busy.id_staff]["overlapping_blocks"]) == 1
    assert by_id[staff_free.id_staff]["has_schedule"] is False
    assert by_id[staff_free.id_staff]["is_busy"] is False

    async with integration_env.session_maker() as session:
        sched_db = await session.scalar(
            select(AcademicSchedule)
            .options(selectinload(AcademicSchedule.class_blocks))
            .where(AcademicSchedule.schedule_id_staff == staff_busy.id_staff)
        )
    assert sched_db is not None
    assert sched_db.schedule_comments is None
    assert len(sched_db.class_blocks) == 1

    # 5. Carga de horario mediante archivo .xlsx real en /availability/upload
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Asignatura", "Código", "Día", "Inicio", "Fin"])
    ws.append(["Redes de Computadores", "ICC410", 2, "14:00", "16:00"])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_buf.seek(0)

    res_upload = await integration_env.client.post(
        "/api/student-staff/availability/upload",
        headers=integration_env.auth_headers("token-free"),
        data={
            "year": str(req_year),
            "semester": str(req_semester),
            "comments": "Cargado desde Excel",
        },
        files={
            "file": (
                "horario.xlsx",
                xlsx_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert res_upload.status_code == status.HTTP_201_CREATED
    uploaded = res_upload.json()
    assert uploaded["schedule_comments"] == "Cargado desde Excel"
    assert len(uploaded["class_blocks"]) == 1
    assert uploaded["class_blocks"][0]["block_subject_code"] == "ICC410"
    assert uploaded["class_blocks"][0]["block_weekday"] == 2
