"""Pruebas unitarias para ActivityLookupService."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.modules.activities.services.activity_lookup_service import (
    ActivityLookupService,
)


@pytest.mark.anyio
async def test_get_activity_windows_by_ids_maps_activities_by_id() -> None:
    """Valida que la consulta en lote devuelva un mapa por id de actividad."""
    session = AsyncMock()
    result = MagicMock()
    first = MagicMock(id_activity="act-001")
    second = MagicMock(id_activity="act-002")
    result.scalars.return_value.all.return_value = [first, second]
    session.execute.return_value = result

    service = ActivityLookupService(session)

    activities = await service.get_activity_windows_by_ids(["act-002", "act-001"])

    assert activities == {"act-001": first, "act-002": second}
    stmt = session.execute.await_args.args[0]
    sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "activities.id_activity IN" in sql


@pytest.mark.anyio
async def test_get_activity_windows_by_ids_without_ids_skips_query() -> None:
    """Valida que una lista vacía no ejecute consultas."""
    session = AsyncMock()

    activities = await ActivityLookupService(session).get_activity_windows_by_ids([])

    assert activities == {}
    session.execute.assert_not_awaited()
