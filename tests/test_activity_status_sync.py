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
async def test_list_activities_no_status_filter() -> None:
    """Valida que sin filtro de estado no se agregue condición de activity_status."""
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result

    repo = ActivityRepository(mock_db)

    await repo.list_activities(activity_status=None)

    assert mock_db.execute.called
    stmt = mock_db.execute.call_args[0][0]
    assert stmt.whereclause is None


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


def test_status_predicate_semantic_consistency() -> None:
    """Valida la lógica booleana del filtro inteligente frente a un conjunto de actividades en memoria."""
    now = datetime(2026, 11, 18, 12, 0, 0, tzinfo=SANTIAGO_TZ)

    act_scheduled_future = create_activity_fixture(
        id_activity="act-1",
        status=ActivityStatus.SCHEDULED,
        start_dt=now + timedelta(hours=1),
        end_dt=now + timedelta(hours=3),
    )
    act_scheduled_expired = create_activity_fixture(
        id_activity="act-2",
        status=ActivityStatus.SCHEDULED,
        start_dt=now - timedelta(hours=4),
        end_dt=now - timedelta(hours=1),
    )
    act_finished_past = create_activity_fixture(
        id_activity="act-3",
        status=ActivityStatus.FINISHED,
        start_dt=now - timedelta(days=2),
        end_dt=now - timedelta(days=1),
    )
    act_cancelled_past = create_activity_fixture(
        id_activity="act-4",
        status=ActivityStatus.CANCELLED,
        start_dt=now - timedelta(hours=5),
        end_dt=now - timedelta(hours=2),
    )
    act_cancelled_future = create_activity_fixture(
        id_activity="act-5",
        status=ActivityStatus.CANCELLED,
        start_dt=now + timedelta(hours=2),
        end_dt=now + timedelta(hours=4),
    )

    activities = [
        act_scheduled_future,
        act_scheduled_expired,
        act_finished_past,
        act_cancelled_past,
        act_cancelled_future,
    ]

    # Predicado SCHEDULED: (status == SCHEDULED) & (end_datetime > now)
    scheduled_matches = [
        act
        for act in activities
        if act.activity_status == ActivityStatus.SCHEDULED
        and act.activity_end_datetime > now
    ]
    assert scheduled_matches == [act_scheduled_future]

    # Predicado FINISHED: (status == FINISHED) | ((status != CANCELLED) & (end_datetime <= now))
    finished_matches = [
        act
        for act in activities
        if (act.activity_status == ActivityStatus.FINISHED)
        or (
            act.activity_status != ActivityStatus.CANCELLED
            and act.activity_end_datetime <= now
        )
    ]
    assert finished_matches == [act_scheduled_expired, act_finished_past]

    # Predicado CANCELLED: status == CANCELLED
    cancelled_matches = [
        act for act in activities if act.activity_status == ActivityStatus.CANCELLED
    ]
    assert cancelled_matches == [act_cancelled_past, act_cancelled_future]
