"""Pruebas unitarias para los esquemas y utilidades de limpieza de notificaciones.

Valida la función clean_description para sanitizar texto plano, remover participantes
convocados en la descripción de Calendar y transformar etiquetas HTML.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.shared.calendar.services.calendar_service import ATTENDEES_NOTE_PREFIX
from app.shared.notifications.schemas.notification_schema import (
    ActivityInfo,
    clean_description,
)

START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
END = START + timedelta(hours=2)


@pytest.mark.parametrize(
    "raw, expected",
    [
        # bloque de participantes en texto plano, armado con la constante compartida
        (
            f"Llevar folletos.\n\n{ATTENDEES_NOTE_PREFIX} a@ufromail.cl, b@ufromail.cl",
            "Llevar folletos.",
        ),
        # marcador partido por etiquetas HTML
        ("Intro<br><b>Participantes</b> convocados: a@ufromail.cl", "Intro"),
        # espacio de no separación (&nbsp;) dentro del marcador
        ("Intro<br>Participantes&nbsp;convocados: a@ufromail.cl", "Intro"),
        # HTML a texto plano
        (
            "<p>Hola &amp; bienvenidos</p><p>Línea 2<br/>Línea 3</p>",
            "Hola & bienvenidos\nLínea 2\nLínea 3",
        ),
        (None, ""),
    ],
)
def test_clean_description(raw: str | None, expected: str) -> None:
    """Valida que la descripción quede en texto plano y sin la lista de participantes convocados."""
    assert clean_description(raw) == expected
    info = ActivityInfo(
        title="T",
        description=raw,
        location=None,
        activity_type="feria",
        start_datetime=START,
        end_datetime=END,
    )
    assert info.description == expected and info.location == ""
