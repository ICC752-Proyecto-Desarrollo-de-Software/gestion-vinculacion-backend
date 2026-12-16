"""Pruebas de integración para autenticación, migraciones y control de acceso RBAC."""

import pytest
from fastapi import status
from sqlalchemy import func, select, text

from app.auth.models.user_model import User
from tests.integration.conftest import (
    IntegrationEnv,
    future_monday_window,
    seed_base_roles,
    seed_coordinator,
)


@pytest.mark.anyio
async def test_health_and_alembic_head_integration(
    integration_env: IntegrationEnv,
) -> None:
    """Verifica /health y que la BD de pruebas esté migrada hasta el head Alembic actual."""
    res = await integration_env.client.get("/health")
    assert res.status_code == status.HTTP_200_OK
    assert res.json() == {"status": "ok", "service": "backend"}

    async with integration_env.session_maker() as session:
        version = await session.scalar(
            text("SELECT version_num FROM alembic_version LIMIT 1")
        )
    assert version == "a033f1afe3aa"


@pytest.mark.anyio
async def test_auth_verify_real_flows_and_idempotency(
    integration_env: IntegrationEnv,
) -> None:
    """Valida GET /api/auth/verify contra PostgreSQL real sin anular guards."""
    async with integration_env.session_maker() as session:
        await seed_base_roles(session)
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.oficial@ufrontera.cl",
            name="Carla",
            lastname="Mendoza",
            token="token-coord-ok",
        )

    integration_env.firebase.register(
        token="token-coord-unregistered",
        email="sin.registro@ufrontera.cl",
        name="No Registrado",
    )
    integration_env.firebase.register(
        token="token-student-first",
        email="laborante.nuevo@ufromail.cl",
        name="Diego Soto",
    )
    integration_env.firebase.register(
        token="token-external-domain",
        email="externo@gmail.com",
        name="Usuario Externo",
    )

    # Sin cabecera Authorization o token desconocido -> 401
    res_no_auth = await integration_env.client.get("/api/auth/verify")
    assert res_no_auth.status_code == status.HTTP_401_UNAUTHORIZED

    res_bad_token = await integration_env.client.get(
        "/api/auth/verify",
        headers=integration_env.auth_headers("token-inexistente"),
    )
    assert res_bad_token.status_code == status.HTTP_401_UNAUTHORIZED

    # Coordinador pre-registrado -> 200
    res_coord = await integration_env.client.get(
        "/api/auth/verify",
        headers=integration_env.auth_headers("token-coord-ok"),
    )
    assert res_coord.status_code == status.HTTP_200_OK
    assert res_coord.json() == {
        "email": "coord.oficial@ufrontera.cl",
        "name": "Carla Mendoza",
        "role": "coordinador",
    }

    # Correo @ufrontera.cl sin pre-registro en BD -> 403
    res_coord_403 = await integration_env.client.get(
        "/api/auth/verify",
        headers=integration_env.auth_headers("token-coord-unregistered"),
    )
    assert res_coord_403.status_code == status.HTTP_403_FORBIDDEN

    # Laborante @ufromail.cl primer login -> auto-crea usuario en BD; segundo login no duplica
    res_student_1 = await integration_env.client.get(
        "/api/auth/verify",
        headers=integration_env.auth_headers("token-student-first"),
    )
    assert res_student_1.status_code == status.HTTP_200_OK
    assert res_student_1.json()["role"] == "laborante"

    res_student_2 = await integration_env.client.get(
        "/api/auth/verify",
        headers=integration_env.auth_headers("token-student-first"),
    )
    assert res_student_2.status_code == status.HTTP_200_OK

    async with integration_env.session_maker() as session:
        student_count = await session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.user_email == "laborante.nuevo@ufromail.cl")
        )
    assert student_count == 1

    # Dominio no institucional -> 403
    res_ext = await integration_env.client.get(
        "/api/auth/verify",
        headers=integration_env.auth_headers("token-external-domain"),
    )
    assert res_ext.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.anyio
async def test_cross_role_rbac_enforcement_against_real_guards(
    integration_env: IntegrationEnv,
) -> None:
    """Valida rechazo 403 entre roles de coordinador y laborante usando guards reales."""
    async with integration_env.session_maker() as session:
        await seed_coordinator(
            session,
            integration_env.firebase,
            email="coord.rbac@ufrontera.cl",
            token="token-coord-rbac",
        )

    integration_env.firebase.register(
        token="token-student-rbac",
        email="student.rbac@ufromail.cl",
        name="Paula Vera",
    )
    res_verify = await integration_env.client.get(
        "/api/auth/verify",
        headers=integration_env.auth_headers("token-student-rbac"),
    )
    assert res_verify.status_code == status.HTTP_200_OK

    # Laborante bloqueado en rutas protegidas por coordinator_guard
    coord_only_routes = [
        ("GET", "/api/student-staff/"),
        ("GET", "/api/certificates/"),
        ("GET", "/api/application-call/"),
    ]
    for method, path in coord_only_routes:
        resp = await integration_env.client.request(
            method,
            path,
            headers=integration_env.auth_headers("token-student-rbac"),
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN, f"{method} {path}"

    start_dt, end_dt, _, _ = future_monday_window(weeks_ahead=2)
    res_create_act = await integration_env.client.post(
        "/api/activities/",
        headers=integration_env.auth_headers("token-student-rbac"),
        json={
            "title": "Intento no autorizado",
            "start_datetime": start_dt.isoformat(),
            "end_datetime": end_dt.isoformat(),
            "activity_type": "charla",
        },
    )
    assert res_create_act.status_code == status.HTTP_403_FORBIDDEN

    # Coordinador bloqueado en rutas protegidas por student_staff_guard
    student_only_routes = [
        ("GET", "/api/application-call/available"),
        ("GET", "/api/certificates/my-certificates"),
        ("GET", "/api/reports/my-kpis"),
    ]
    for method, path in student_only_routes:
        resp = await integration_env.client.request(
            method,
            path,
            headers=integration_env.auth_headers("token-coord-rbac"),
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN, f"{method} {path}"
