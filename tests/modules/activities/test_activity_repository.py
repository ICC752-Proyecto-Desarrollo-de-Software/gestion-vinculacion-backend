"""Pruebas unitarias para ActivityRepository."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.modules.activities.repositories.activity_repository import (
    ActivityRepository,
)


@pytest.mark.anyio
async def test_get_by_ids_queries_activities_in_batch() -> None:
    """Valida que get_by_ids ejecute una sola consulta y devuelva las filas."""
    session = AsyncMock()
    result = MagicMock()
    first = MagicMock(id_activity="act-001")
    second = MagicMock(id_activity="act-002")
    result.scalars.return_value.all.return_value = [first, second]
    session.execute.return_value = result

    activities = await ActivityRepository(session).get_by_ids(["act-002", "act-001"])

    assert activities == [first, second]
    stmt = session.execute.await_args.args[0]
    sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "activities.id_activity IN" in sql


@pytest.mark.anyio
async def test_get_by_ids_without_ids_skips_query() -> None:
    """Valida que una lista vacía no ejecute consultas."""
    session = AsyncMock()

    activities = await ActivityRepository(session).get_by_ids([])

    assert activities == []
    session.execute.assert_not_awaited()
