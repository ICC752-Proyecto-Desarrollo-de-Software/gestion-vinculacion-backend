"""Modelo ORM de la tabla `call_applications`.

Cada registro es la respuesta de un laborante a una convocatoria.
La fila se crea cuando el laborante responde, no al convocar.
Mientras la convocatoria esté abierta, el laborante puede cambiar su respuesta:
se actualiza la misma fila y `application_responded_at`.
Al confirmar la selección, en una sola transacción, los elegidos pasan a `seleccionada`
y se crea su fila en `activity_staff`; el resto de las `aceptada` pasa a `en_espera`.
La posición en la lista de espera no se guarda: se calcula ordenando por `application_responded_at`.
"""

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.application_call.models.application_call_model import (
        ApplicationCall,
    )
    from app.modules.student_staff.models.student_staff_model import StudentStaff


class ApplicationStatus(StrEnum):
    """Estados de la respuesta de un laborante a una convocatoria."""

    ACCEPTED = "aceptada"
    REJECTED = "rechazada"
    SELECTED = "seleccionada"
    WAITLISTED = "en_espera"


class CallApplication(Base):
    """Respuesta de un laborante a una convocatoria.

    Attributes:
        id_application (int): Identificador de la postulación.
        application_id_call (int): Vínculo con la convocatoria.
        application_id_staff (int): Vínculo con el laborante que responde.
        application_status (ApplicationStatus): Estado de la respuesta {aceptada; rechazada; seleccionada; en_espera}.
        application_responded_at (datetime): Fecha y hora de la última respuesta. Define el orden de llegada y el de la lista de espera.
        call (ApplicationCall): Convocatoria a la que responde el laborante.
        student_staff (StudentStaff): Laborante que responde.
    """

    __tablename__ = "call_applications"
    # Un laborante tiene a lo más una respuesta por convocatoria.
    __table_args__ = (UniqueConstraint("application_id_call", "application_id_staff"),)

    id_application: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Al eliminar la convocatoria se eliminan también sus respuestas.
    application_id_call: Mapped[int] = mapped_column(
        ForeignKey("application_calls.id_call", ondelete="CASCADE"),
        nullable=False,
    )
    # Al eliminar el laborante se eliminan también sus respuestas.
    application_id_staff: Mapped[int] = mapped_column(
        ForeignKey("student_staff.id_staff", ondelete="CASCADE"),
        nullable=False,
    )
    # ENUM nativo de PostgreSQL; `values_callable` persiste los valores ("aceptada") y no los nombres ("ACCEPTED").
    application_status: Mapped[ApplicationStatus] = mapped_column(
        Enum(
            ApplicationStatus,
            name="application_status",
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
    )
    application_responded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    call: Mapped[ApplicationCall] = relationship(back_populates="applications")
    # Relación unidireccional: `student_staff` no debe depender de `application_call`.
    student_staff: Mapped[StudentStaff] = relationship()
