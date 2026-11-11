"""Pruebas unitarias para el cálculo dinámico del estado de actividades."""

from datetime import UTC, datetime, timedelta

from app.modules.activities.models.activity_model import ActivityStatus
from app.modules.activities.services.activity_service import _compute_effective_status


def test_compute_effective_status_scheduled_future() -> None:
    """Valida que una actividad con fecha fin en el futuro se mantenga programada."""
    future = datetime.now(UTC) + timedelta(days=2)
    assert (
        _compute_effective_status(ActivityStatus.SCHEDULED, future)
        == ActivityStatus.SCHEDULED
    )


def test_compute_effective_status_scheduled_past() -> None:
    """Valida que una actividad con fecha fin en el pasado transicione automáticamente a finalizada."""
    past = datetime.now(UTC) - timedelta(hours=1)
    assert (
        _compute_effective_status(ActivityStatus.SCHEDULED, past)
        == ActivityStatus.FINISHED
    )


def test_compute_effective_status_cancelled_preserved() -> None:
    """Valida que una actividad cancelada permanezca cancelada independientemente de la fecha."""
    past = datetime.now(UTC) - timedelta(days=5)
    future = datetime.now(UTC) + timedelta(days=5)
    assert (
        _compute_effective_status(ActivityStatus.CANCELLED, past)
        == ActivityStatus.CANCELLED
    )
    assert (
        _compute_effective_status(ActivityStatus.CANCELLED, future)
        == ActivityStatus.CANCELLED
    )
