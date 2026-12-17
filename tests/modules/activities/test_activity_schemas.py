"""Pruebas unitarias para los esquemas Pydantic del módulo de actividades.

Valida la construcción, tipos de datos, restricciones cronológicas y actualización
parcial de campos en ActivityCreate y ActivityUpdate.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.activities.models.activity_model import ActivityType
from app.modules.activities.schemas.activity_schema import (
    ActivityCreate,
    ActivityUpdate,
)


@pytest.fixture
def sample_activity_create_payload() -> ActivityCreate:
    """Genera datos de prueba válidos para crear una actividad."""
    now = datetime.now(UTC)
    return ActivityCreate(
        title="Taller Vocacional Liceo Pablo Neruda",
        description="Charla y talleres prácticos de ingeniería.",
        location="Temuco, Calle Balmaceda 123",
        start_datetime=now + timedelta(days=2),
        end_datetime=now + timedelta(days=2, hours=3),
        activity_type=ActivityType.VOCATIONAL_WORKSHOP,
        activity_hourly_payment=30000,
        attendees=["laborante@ufromail.cl"],
    )


def test_activity_schema_validation_success(
    sample_activity_create_payload: ActivityCreate,
) -> None:
    """Valida la creación correcta de esquemas Pydantic para actividades."""
    assert (
        sample_activity_create_payload.title == "Taller Vocacional Liceo Pablo Neruda"
    )
    assert (
        sample_activity_create_payload.activity_type == ActivityType.VOCATIONAL_WORKSHOP
    )
    assert sample_activity_create_payload.activity_hourly_payment == 30000
    assert (
        sample_activity_create_payload.end_datetime
        > sample_activity_create_payload.start_datetime
    )


def test_activity_schema_validation_invalid_dates() -> None:
    """Valida que falle si la fecha de término es anterior o igual a la de inicio."""
    now = datetime.now(UTC)
    with pytest.raises(ValueError, match="estrictamente posterior"):
        ActivityCreate(
            title="Actividad Inválida",
            start_datetime=now + timedelta(hours=2),
            end_datetime=now + timedelta(hours=1),
            activity_type=ActivityType.TALK,
        )


def test_activity_update_schema_validation() -> None:
    """Valida la actualización parcial de atributos de una actividad."""
    update = ActivityUpdate(
        title="Título Actualizado",
        activity_hourly_payment=45000,
    )
    assert update.title == "Título Actualizado"
    assert update.activity_hourly_payment == 45000
    assert update.location is None
