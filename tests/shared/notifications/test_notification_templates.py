"""Pruebas unitarias para el renderizado de plantillas de notificación por correo.

Valida el formateo en español para fechas, horas de Chile y montos CLP, sanitización
de cabeceras contra inyecciones CRLF, renderizado HTML y texto plano por tipo de notificación
y escape seguro contra XSS.
"""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.shared.notifications.schemas.notification_schema import (
    ActivityCancelledPayload,
    ActivityInfo,
    ActivityInvitationPayload,
    ActivityRescheduledPayload,
    CallOpenedPayload,
    RecipientInfo,
    StaffAssignedPayload,
)
from app.shared.notifications.services.template_renderer_service import (
    TemplateRenderer,
    build_google_calendar_url,
    format_clp,
    format_date_es,
    format_datetime_es,
    sanitize_header,
)

INVITATIONS_URL = "https://front.test/invitaciones"


def _activity(**overrides: Any) -> ActivityInfo:
    """Construye un objeto ActivityInfo con valores por defecto para pruebas."""
    data = {
        "title": "Feria Científica",
        "description": "Descripción de la feria",
        "location": "Gimnasio",
        "activity_type": "Feria",
        "start_datetime": datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
        "end_datetime": datetime(2026, 11, 10, 15, 0, tzinfo=UTC),
        "hourly_payment": 30000,
        "coordinator_name": "Carlos Soto",
        "coordinator_email": "carlos@ufrontera.cl",
    }
    data.update(overrides)
    return ActivityInfo(**data)


def test_format_datetime_es_uses_santiago_offsets() -> None:
    """Valida el cálculo horario en huso horario América/Santiago en verano e invierno."""
    assert (
        format_datetime_es(datetime(2026, 11, 10, 12, 0, tzinfo=UTC))
        == "martes 10 de noviembre de 2026, 09:00"
    )
    assert (
        format_datetime_es(datetime(2026, 7, 15, 12, 0, tzinfo=UTC))
        == "miércoles 15 de julio de 2026, 08:00"
    )


def test_naive_datetime_is_treated_as_santiago_time() -> None:
    """Valida que una fecha sin zona horaria sea tratada asumiendo horario de Santiago."""
    assert (
        format_datetime_es(datetime(2026, 11, 10, 9, 0))
        == "martes 10 de noviembre de 2026, 09:00"
    )


def test_format_date_clp_and_sanitize_header() -> None:
    """Valida formateo de moneda CLP, fechas en texto y reemplazo de CRLF en cabeceras."""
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
            ActivityInvitationPayload(activity=_activity()),
            "Invitación a actividad: Feria Científica (10 de noviembre de 2026)",
            ["El coordinador te invitó a participar", INVITATIONS_URL],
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
def test_render_each_notification_type(
    payload: (
        CallOpenedPayload
        | StaffAssignedPayload
        | ActivityInvitationPayload
        | ActivityCancelledPayload
        | ActivityRescheduledPayload
    ),
    expected_subject: str,
    expected_extras: list[str],
) -> None:
    """Valida el asunto y contenido para cada plantilla de notificación."""
    out = TemplateRenderer(INVITATIONS_URL).render(
        payload, RecipientInfo(name="Ana Pérez", email="ana@ufromail.cl")
    )
    assert out.subject == expected_subject
    for body in (out.html, out.text):
        assert "Ana Pérez" in body
        assert "Feria Científica" in body
        assert "Gimnasio" in body
        assert all(extra in body for extra in expected_extras)
    if isinstance(payload, StaffAssignedPayload):
        assert "calendar.google.com" in out.html
        assert "calendar.google.com" in out.text
        assert "Añadir a Google Calendar" in out.html
        assert "Añadir a Google Calendar" in out.text
    else:
        assert "calendar.google.com" not in out.html


def test_activity_invitation_is_pending_and_not_an_assignment() -> None:
    """Valida que la invitación se presente como pendiente y nunca como asignación confirmada."""
    out = TemplateRenderer(INVITATIONS_URL).render(
        ActivityInvitationPayload(activity=_activity()),
        RecipientInfo(name="Ana Pérez", email="ana@ufromail.cl"),
    )
    for body in (out.html, out.text):
        assert "queda pendiente hasta que la aceptes o la rechaces" in body
        assert "asignado/a" not in body


def test_build_google_calendar_url_encodes_parameters() -> None:
    """Verifica que la URL generada para Google Calendar contenga los parámetros y codificación correctos."""
    act = _activity(
        title="Taller de Robótica & IA",
        description="Descripción con caracteres especiales: & = ? /",
        location="Laboratorio L-102",
        start_datetime=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
        end_datetime=datetime(2026, 11, 10, 15, 0, tzinfo=UTC),
    )
    url = build_google_calendar_url(act)
    assert url.startswith("https://calendar.google.com/calendar/render?")
    assert "action=TEMPLATE" in url
    assert "dates=20261110T120000Z%2F20261110T150000Z" in url
    assert "text=Taller+de+Rob%C3%B3tica+%26+IA" in url
    assert "Laboratorio+L-102" in url


def test_staff_assigned_template_renders_calendar_cta() -> None:
    """Verifica que las plantillas HTML y TXT de asignación incluyan el enlace CTA para agregar a Calendar."""
    act = _activity()
    payload = StaffAssignedPayload(activity=act, via_call=True)
    out = TemplateRenderer(INVITATIONS_URL).render(
        payload, RecipientInfo(name="Ana Pérez", email="ana@ufromail.cl")
    )
    # En HTML debe haber un botón con estilo y enlace a calendar.google.com
    assert 'href="https://calendar.google.com/calendar/render?' in out.html
    assert "Añadir a Google Calendar" in out.html
    # En texto plano debe aparecer la URL completa
    assert (
        "Añadir a Google Calendar: https://calendar.google.com/calendar/render?"
        in out.text
    )


def test_payment_and_coordinator_are_shown_only_when_present() -> None:
    """Valida que los campos de pago y coordinador aparezcan únicamente si tienen valor asignado."""
    renderer = TemplateRenderer(INVITATIONS_URL)
    recipient = RecipientInfo(name="Ana Pérez", email="ana@ufromail.cl")
    full = renderer.render(ActivityCancelledPayload(activity=_activity()), recipient)
    assert "$30.000" in full.text and "carlos@ufrontera.cl" in full.text
    assert "Pago por hora: $30.000" in full.text
    bare = renderer.render(
        ActivityCancelledPayload(
            activity=_activity(
                hourly_payment=None, coordinator_name=None, coordinator_email=None
            )
        ),
        recipient,
    )
    assert "$" not in bare.text and "Pago" not in bare.text
    assert "Coordinador" not in bare.text


def test_untrusted_title_is_escaped_and_sanitized() -> None:
    """Valida escape HTML contra XSS y sanitización de retorno de carro en asuntos."""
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
