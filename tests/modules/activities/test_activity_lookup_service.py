"""Pruebas unitarias para ActivityLookupService."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.modules.activities.services.activity_lookup_service import (
    ActivityLookupService,
)


@pytest.mark.anyio
async def test_get_activity_windows_by_ids_maps_activities_by_id() -> None:
    """Valida que el servicio delegue la consulta y mapee por id de actividad."""
    session = MagicMock()
    first = MagicMock(id_activity="act-001")
    second = MagicMock(id_activity="act-002")

    with patch(
        "app.modules.activities.services.activity_lookup_service.ActivityRepository"
    ) as repository_cls:
        repository_cls.return_value.get_by_ids = AsyncMock(return_value=[first, second])
        service = ActivityLookupService(session)

        activities = await service.get_activity_windows_by_ids(["act-002", "act-001"])

    assert activities == {"act-001": first, "act-002": second}
    repository_cls.assert_called_once_with(session)
    repository_cls.return_value.get_by_ids.assert_awaited_once_with(
        ["act-002", "act-001"]
    )


@pytest.mark.anyio
async def test_get_activity_windows_by_ids_without_ids_skips_query() -> None:
    """Valida que una lista vacía no consulte al repositorio."""
    session = MagicMock()

    with patch(
        "app.modules.activities.services.activity_lookup_service.ActivityRepository"
    ) as repository_cls:
        repository_cls.return_value.get_by_ids = AsyncMock()
        activities = await ActivityLookupService(session).get_activity_windows_by_ids(
            []
        )

    assert activities == {}
    repository_cls.return_value.get_by_ids.assert_not_awaited()
