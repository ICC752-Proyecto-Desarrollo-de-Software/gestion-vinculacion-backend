from datetime import UTC, datetime

import pytest

from app.shared.notifications.schemas.notification_schema import (
    ActivityCancelledPayload,
    ActivityInfo,
    ActivityRescheduledPayload,
    CallOpenedPayload,
    RecipientInfo,
    StaffAssignedPayload,
)
from app.shared.notifications.services.template_renderer_service import (
    TemplateRenderer,
    format_clp,
    format_date_es,
    format_datetime_es,
    sanitize_header,
)

INVITATIONS_URL = "https://front.test/invitaciones"


def _activity(**overrides) -> ActivityInfo:
    data = {
        "title": "Feria Científica",
        "description": "Descripción de la feria",
        "location": "Gimnasio",
        "activity_type": "Feria",
        "start_datetime": datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
        "end_datetime": datetime(2026, 11, 10, 15, 0, tzinfo=UTC),
        "payment": 30000,
        "coordinator_name": "Carlos Soto",
        "coordinator_email": "carlos@ufrontera.cl",
    }
    data.update(overrides)
    return ActivityInfo(**data)


def test_format_datetime_es_uses_santiago_offsets():
    assert (
        format_datetime_es(datetime(2026, 11, 10, 12, 0, tzinfo=UTC))
        == "martes 10 de noviembre de 2026, 09:00"
    )
    assert (
        format_datetime_es(datetime(2026, 7, 15, 12, 0, tzinfo=UTC))
        == "miércoles 15 de julio de 2026, 08:00"
    )


def test_naive_datetime_is_treated_as_santiago_time():
    assert (
        format_datetime_es(datetime(2026, 11, 10, 9, 0))
        == "martes 10 de noviembre de 2026, 09:00"
    )


def test_format_date_clp_and_sanitize_header():
    assert format_date_es(datetime(2026, 11, 10, 12, 0, tzinfo=UTC)) == (
        "10 de noviembre de 2026"
    )
    assert format_clp(30000) == "$30.000"
    assert sanitize_header("a\r\nb\nc") == "a  b c"


@pytest.mark.parametrize(
    "payload, expected_subject, expected_extras",
    [
        (
            CallOpenedPayload(
                activity=_activity(), degree_names=["Ing. Civil Informática"]
            ),
            "Nueva convocatoria: Feria Científica – 10 de noviembre de 2026",
            ["Ing. Civil Informática", INVITATIONS_URL],
        ),
        (
            CallOpenedPayload(activity=_activity(), degree_names=[]),
            "Nueva convocatoria: Feria Científica – 10 de noviembre de 2026",
            ["Todas las carreras", INVITATIONS_URL],
        ),
        (
            StaffAssignedPayload(activity=_activity(), via_call=True),
            "Confirmado: quedaste asignado/a a Feria Científica",
            ["Fuiste seleccionado/a en la convocatoria"],
        ),
        (
            StaffAssignedPayload(activity=_activity(), via_call=False),
            "Confirmado: quedaste asignado/a a Feria Científica",
            ["El coordinador te asignó directamente"],
        ),
        (
            ActivityCancelledPayload(activity=_activity()),
            "Actividad cancelada: Feria Científica (10 de noviembre de 2026)",
            ["cancelada"],
        ),
        (
            ActivityRescheduledPayload(
                activity=_activity(),
                previous_start=datetime(2026, 11, 9, 12, 0, tzinfo=UTC),
                previous_end=datetime(2026, 11, 9, 15, 0, tzinfo=UTC),
            ),
            "Cambio de horario: Feria Científica",
            [
                "lunes 9 de noviembre de 2026, 09:00",
                "martes 10 de noviembre de 2026, 09:00",
            ],
        ),
    ],
)
def test_render_each_notification_type(payload, expected_subject, expected_extras):
    out = TemplateRenderer(INVITATIONS_URL).render(
        payload, RecipientInfo(name="Ana Pérez", email="ana@ufromail.cl")
    )
    assert out.subject == expected_subject
    for body in (out.html, out.text):
        assert "Ana Pérez" in body
        assert "Feria Científica" in body
        assert "Gimnasio" in body
        assert all(extra in body for extra in expected_extras)
    assert "calendar.google.com" not in out.html


def test_payment_and_coordinator_are_shown_only_when_present():
    renderer = TemplateRenderer(INVITATIONS_URL)
    recipient = RecipientInfo(name="Ana Pérez", email="ana@ufromail.cl")
    full = renderer.render(ActivityCancelledPayload(activity=_activity()), recipient)
    assert "$30.000" in full.text and "carlos@ufrontera.cl" in full.text
    bare = renderer.render(
        ActivityCancelledPayload(
            activity=_activity(
                payment=None, coordinator_name=None, coordinator_email=None
            )
        ),
        recipient,
    )
    assert "$" not in bare.text and "Pago" not in bare.text
    assert "Coordinador" not in bare.text


def test_untrusted_title_is_escaped_and_sanitized():
    renderer = TemplateRenderer(INVITATIONS_URL)
    recipient = RecipientInfo(name="Ana Pérez", email="ana@ufromail.cl")
    payload = ActivityCancelledPayload(
        activity=ActivityInfo(
            title="<script>x</script>\r\n& Co",
            description="a < b & c",
            activity_type="Feria",
            start_datetime=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
            end_datetime=datetime(2026, 11, 10, 15, 0, tzinfo=UTC),
        )
    )
    out = renderer.render(payload, recipient)
    assert "<script>" not in out.html
    assert "&lt;script&gt;" in out.html
    assert "a &lt; b &amp; c" in out.html
    assert "<script>x</script>" in out.text
    assert "a < b & c" in out.text
    assert "&amp;" not in out.text
    assert "\r" not in out.subject and "\n" not in out.subject
