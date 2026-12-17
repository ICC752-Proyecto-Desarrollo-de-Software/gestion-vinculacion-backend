"""Modelo ORM de la tabla `activity_invitations`.

Cada registro es la invitación directa de un coordinador a un laborante para una actividad.
Es uno de los tres caminos para participar en una actividad, junto a la asignación directa
y la convocatoria masiva.
Al aceptar se crea (o reactiva) la participación en `activity_staff`; al rechazar no.
Para reinvitar se reutiliza la misma fila: vuelve a `pendiente` y se actualiza `invitation_sent_at`.
"""

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.activities.models.activity_model import Activity
    from app.modules.student_staff.models.student_staff_model import StudentStaff


class InvitationStatus(StrEnum):
    """Estados de una invitación directa."""

    PENDING = "pendiente"
    ACCEPTED = "aceptada"
    REJECTED = "rechazada"


class ActivityInvitation(Base):
    """Invitación directa de un coordinador a un laborante para una actividad.

    Attributes:
        id_invitation (int): Identificador de la invitación.
        invitation_id_activity (str): Vínculo con la actividad a la que se invita.
        invitation_id_staff (int): Vínculo con el laborante invitado.
        invitation_status (InvitationStatus): Estado de la invitación {pendiente; aceptada; rechazada}.
        invitation_sent_at (datetime): Fecha y hora del último envío. Se actualiza al reinvitar.
        invitation_responded_at (datetime | None): Fecha y hora de la respuesta. Nula mientras esté pendiente.
        activity (Activity): Actividad a la que se invita.
        student_staff (StudentStaff): Laborante invitado.
    """

    __tablename__ = "activity_invitations"
    __table_args__ = (
        # Un laborante tiene a lo más una invitación por actividad.
        UniqueConstraint("invitation_id_activity", "invitation_id_staff"),
        Index(
            "ix_activity_invitations_staff_status",
            "invitation_id_staff",
            "invitation_status",
        ),
        # Pendiente <=> sin fecha de respuesta.
        CheckConstraint(
            "(invitation_status = 'pendiente') = (invitation_responded_at IS NULL)",
            name="invitation_responded_at_valid",
        ),
    )

    id_invitation: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Al eliminar la actividad se eliminan también sus invitaciones.
    invitation_id_activity: Mapped[str] = mapped_column(
        ForeignKey("activities.id_activity", ondelete="CASCADE"),
        nullable=False,
    )
    # Al eliminar el laborante se eliminan también sus invitaciones.
    invitation_id_staff: Mapped[int] = mapped_column(
        ForeignKey("student_staff.id_staff", ondelete="CASCADE"),
        nullable=False,
    )
    # ENUM nativo de PostgreSQL; `values_callable` persiste los valores ("pendiente") y no los nombres ("PENDING").
    invitation_status: Mapped[InvitationStatus] = mapped_column(
        Enum(
            InvitationStatus,
            name="invitation_status",
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
        default=InvitationStatus.PENDING,
        server_default=InvitationStatus.PENDING.value,
    )
    invitation_sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    invitation_responded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relaciones unidireccionales: `activities` y `student_staff` no deben depender de `application_call`.
    activity: Mapped[Activity] = relationship()
    student_staff: Mapped[StudentStaff] = relationship()
