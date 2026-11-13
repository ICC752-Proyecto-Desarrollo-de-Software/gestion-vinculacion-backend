"""Pruebas del esquema del modelo `ActivityInvitation`; se valida la metadata sin conexión a la base."""

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.orm import configure_mappers

from app.modules.activities.models.activity_model import Activity
from app.modules.application_call.models import ActivityInvitation, InvitationStatus
from app.modules.student_staff.models.student_staff_model import StudentStaff

TABLE = ActivityInvitation.__table__


def test_invitation_status_is_native_enum_defaulting_to_pending() -> None:
    """El estado usa el ENUM nativo `invitation_status`, persiste valores y parte en `pendiente`."""
    column = TABLE.c.invitation_status
    assert column.type.name == "invitation_status"
    assert [s.value for s in InvitationStatus] == ["pendiente", "aceptada", "rechazada"]
    assert column.type.enums == [s.value for s in InvitationStatus]
    assert column.nullable is False
    assert column.default.arg == InvitationStatus.PENDING
    assert column.server_default.arg == "pendiente"


def test_foreign_keys_cascade_on_delete() -> None:
    """Las FKs a actividad y laborante son obligatorias y se eliminan en cascada."""
    fks = {fk.parent.name: fk for fk in TABLE.foreign_keys}
    assert fks["invitation_id_activity"].target_fullname == "activities.id_activity"
    assert fks["invitation_id_staff"].target_fullname == "student_staff.id_staff"
    assert {fk.ondelete for fk in fks.values()} == {"CASCADE"}
    assert TABLE.c.invitation_id_activity.nullable is False
    assert TABLE.c.invitation_id_staff.nullable is False


def test_integrity_constraints() -> None:
    """Una invitación por par actividad-laborante y fecha de respuesta coherente con el estado."""
    (unique,) = [c for c in TABLE.constraints if isinstance(c, UniqueConstraint)]
    assert unique.name == "uq_activity_invitations_invitation_id_activity"
    assert [c.name for c in unique.columns] == [
        "invitation_id_activity",
        "invitation_id_staff",
    ]

    (check,) = [c for c in TABLE.constraints if isinstance(c, CheckConstraint)]
    assert check.name == "ck_activity_invitations_invitation_responded_at_valid"
    assert str(check.sqltext) == (
        "(invitation_status = 'pendiente') = (invitation_responded_at IS NULL)"
    )


def test_relationships_resolve() -> None:
    """Las relaciones del modelo se configuran y apuntan a `Activity` y `StudentStaff`."""
    configure_mappers()
    relationships = ActivityInvitation.__mapper__.relationships
    assert relationships["activity"].mapper.class_ is Activity
    assert relationships["student_staff"].mapper.class_ is StudentStaff
