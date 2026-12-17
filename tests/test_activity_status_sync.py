"""Pruebas de sincronización y consulta inteligente de estados de actividades.

Valida el comportamiento del repositorio de actividades:
1. Consulta inteligente en list_activities para estados FINISHED, SCHEDULED y CANCELLED.
2. Actualización masiva atómica (batch update) en update_expired_activities_status.
3. Consistencia semántica de los predicados de estado frente a marcas temporales.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.repositories.activity_repository import ActivityRepository
from app.modules.activities.services.activity_service import _compute_effective_status
from app.shared.time_utils import SANTIAGO_TZ


def create_activity_fixture(
    id_activity: str,
    status: ActivityStatus,
    start_dt: datetime,
    end_dt: datetime,
    id_coordinator: int = 1,
) -> Activity:
    """Construye una instancia de Activity para validaciones unitarias."""
    return Activity(
        id_activity=id_activity,
        activity_start_datetime=start_dt,
        activity_end_datetime=end_dt,
        activity_type=ActivityType.TALK,
        activity_status=status,
        activity_hourly_payment=25000,
        activity_id_coordinator=id_coordinator,
    )


@pytest.mark.anyio
async def test_list_activities_filter_finished_clause() -> None:
    """Valida que el filtro FINISHED incluya finalizadas explícitas y programadas vencidas no canceladas."""
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result

    repo = ActivityRepository(mock_db)
    ref_now = datetime(2026, 11, 18, 12, 0, 0, tzinfo=SANTIAGO_TZ)

    await repo.list_activities(activity_status=ActivityStatus.FINISHED, now=ref_now)

    assert mock_db.execute.called
    stmt = mock_db.execute.call_args[0][0]
    where_str = str(stmt.whereclause)

    # Debe contener condición OR con finalizada o (no cancelada y fecha_fin <= ref)
    assert "activities.activity_status =" in where_str
    assert "OR" in where_str
    assert "activities.activity_status !=" in where_str
    assert "activities.activity_end_datetime <=" in where_str


@pytest.mark.anyio
async def test_list_activities_filter_scheduled_clause() -> None:
    """Valida que el filtro SCHEDULED restrinja a programadas cuya fecha de término sea futura."""
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result

    repo = ActivityRepository(mock_db)
    ref_now = datetime(2026, 11, 18, 12, 0, 0, tzinfo=SANTIAGO_TZ)

    await repo.list_activities(activity_status=ActivityStatus.SCHEDULED, now=ref_now)

    assert mock_db.execute.called
    stmt = mock_db.execute.call_args[0][0]
    where_str = str(stmt.whereclause)

    # Debe contener condición AND entre status programada y fecha término > ref
    assert "activities.activity_status =" in where_str
    assert "activities.activity_end_datetime >" in where_str


@pytest.mark.anyio
async def test_list_activities_filter_cancelled_clause() -> None:
    """Valida que el filtro CANCELLED busque exclusivamente actividades canceladas."""
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result

    repo = ActivityRepository(mock_db)
    ref_now = datetime(2026, 11, 18, 12, 0, 0, tzinfo=SANTIAGO_TZ)

    await repo.list_activities(activity_status=ActivityStatus.CANCELLED, now=ref_now)

    assert mock_db.execute.called
    stmt = mock_db.execute.call_args[0][0]
    where_str = str(stmt.whereclause)

    assert "activities.activity_status =" in where_str
    # No debe filtrar por fecha término
    assert "activities.activity_end_datetime" not in where_str


@pytest.mark.anyio
async def test_list_activities_no_status_filter_excludes_cancelled() -> None:
    """Valida que por defecto se excluyan las actividades canceladas."""
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result

    repo = ActivityRepository(mock_db)

    await repo.list_activities(activity_status=None)

    assert mock_db.execute.called
    stmt = mock_db.execute.call_args[0][0]
    where_str = str(stmt.whereclause)
    assert "activities.activity_status !=" in where_str


@pytest.mark.anyio
async def test_update_expired_activities_status_execution() -> None:
    """Valida la sentencia de batch update y confirmación atómica en PostgreSQL."""
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.rowcount = 3
    mock_db.execute.return_value = mock_result

    repo = ActivityRepository(mock_db)
    ref_now = datetime(2026, 11, 18, 12, 0, 0, tzinfo=SANTIAGO_TZ)

    affected = await repo.update_expired_activities_status(now=ref_now)

    assert affected == 3
    mock_db.execute.assert_awaited_once()
    mock_db.commit.assert_awaited_once()

    stmt = mock_db.execute.call_args[0][0]
    where_str = str(stmt.whereclause)
    assert "activities.activity_status =" in where_str
    assert "activities.activity_end_datetime <=" in where_str


@pytest.mark.anyio
async def test_update_activities_status_batch_zero_rowcount() -> None:
    """Valida que update_activities_status_batch retorne 0 si rowcount es 0 o lista vacía."""
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.rowcount = 0
    mock_db.execute.return_value = mock_result

    repo = ActivityRepository(mock_db)
    affected = await repo.update_activities_status_batch(
        ["evt-none"], ActivityStatus.CANCELLED
    )
    assert affected == 0

    mock_db.reset_mock()
    affected_empty = await repo.update_activities_status_batch(
        [], ActivityStatus.CANCELLED
    )
    assert affected_empty == 0
    mock_db.execute.assert_not_called()


def test_build_status_clause_and_effective_status_consistency() -> None:
    """Valida que _build_status_clause y _compute_effective_status sean consistentes entre sí."""
    now = datetime.now(SANTIAGO_TZ)
    h1, h3 = timedelta(hours=1), timedelta(hours=3)

    act_sch_fut = create_activity_fixture(
        "a1", ActivityStatus.SCHEDULED, now + h1, now + h3
    )
    act_sch_exp = create_activity_fixture(
        "a2", ActivityStatus.SCHEDULED, now - h3, now - h1
    )
    act_fin = create_activity_fixture("a3", ActivityStatus.FINISHED, now - h3, now - h1)
    act_canc = create_activity_fixture(
        "a4", ActivityStatus.CANCELLED, now - h3, now - h1
    )

    assert (
        _compute_effective_status(
            act_sch_fut.activity_status, act_sch_fut.activity_end_datetime
        )
        == ActivityStatus.SCHEDULED
    )
    assert (
        _compute_effective_status(
            act_sch_exp.activity_status, act_sch_exp.activity_end_datetime
        )
        == ActivityStatus.FINISHED
    )
    assert (
        _compute_effective_status(
            act_fin.activity_status, act_fin.activity_end_datetime
        )
        == ActivityStatus.FINISHED
    )
    assert (
        _compute_effective_status(
            act_canc.activity_status, act_canc.activity_end_datetime
        )
        == ActivityStatus.CANCELLED
    )

    finished_sql = str(
        ActivityRepository._build_status_clause(ActivityStatus.FINISHED, now)
    )
    scheduled_sql = str(
        ActivityRepository._build_status_clause(ActivityStatus.SCHEDULED, now)
    )
    cancelled_sql = str(
        ActivityRepository._build_status_clause(ActivityStatus.CANCELLED, now)
    )

    assert "OR" in finished_sql
    assert "activities.activity_end_datetime <=" in finished_sql
    assert "activities.activity_end_datetime >" in scheduled_sql
    assert "activities.activity_end_datetime" not in cancelled_sql


def test_build_status_clause_preserves_cancelled_regardless_of_dates() -> None:
    """Valida que el cálculo de estado y la cláusula SQL ignoren fechas en actividades canceladas."""
    now = datetime.now(SANTIAGO_TZ)
    h1, h3 = timedelta(hours=1), timedelta(hours=3)
    act_canc_past = create_activity_fixture(
        "a1", ActivityStatus.CANCELLED, now - h3, now - h1
    )
    act_canc_fut = create_activity_fixture(
        "a2", ActivityStatus.CANCELLED, now + h1, now + h3
    )

    assert (
        _compute_effective_status(
            act_canc_past.activity_status, act_canc_past.activity_end_datetime
        )
        == ActivityStatus.CANCELLED
    )
    assert (
        _compute_effective_status(
            act_canc_fut.activity_status, act_canc_fut.activity_end_datetime
        )
        == ActivityStatus.CANCELLED
    )
    cancelled_clause = ActivityRepository._build_status_clause(
        ActivityStatus.CANCELLED, now
    )
    assert "activities.activity_status =" in str(cancelled_clause)
    assert "activities.activity_end_datetime" not in str(cancelled_clause)
