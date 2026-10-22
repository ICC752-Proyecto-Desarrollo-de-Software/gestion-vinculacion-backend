"""Modelo ORM de la tabla `activity_staff`.

Cada registro es la participación de un laborante en una actividad y su asistencia.
Puede existir sin convocatoria: el coordinador puede asignar a un laborante directamente.
Las convocatorias no tienen cupo: si un seleccionado se baja o no asiste,
el coordinador marca `act_staff_attended = FALSE`.
Es la base del informe de pago (RF-19), que solo considera las filas con `TRUE`;
por eso las FK usan ON DELETE RESTRICT.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.activities.models.activity_model import Activity
    from app.modules.student_staff.models.student_staff_model import StudentStaff


class ActivityStaff(Base):
    """Participación de un laborante en una actividad.

    Attributes:
        id_activity_staff (int): Identificador del registro de participación.
        act_staff_id_activity (str): Vínculo con la actividad.
        act_staff_id_staff (int): Vínculo con el laborante que participa.
        act_staff_attended (bool | None): Asistencia del laborante {None: sin registrar; True: asistió; False: no asistió o se bajó}.
        act_staff_assigned_at (datetime): Fecha y hora en que se asignó el laborante a la actividad.
        act_staff_attendance_at (datetime | None): Fecha y hora en que se registró la asistencia.
        activity (Activity): Actividad en la que participa el laborante.
        student_staff (StudentStaff): Laborante que participa.
    """

    __tablename__ = "activity_staff"
    # Un laborante participa a lo más una vez en cada actividad.
    __table_args__ = (UniqueConstraint("act_staff_id_activity", "act_staff_id_staff"),)

    id_activity_staff: Mapped[int] = mapped_column(Integer, primary_key=True)
    act_staff_id_activity: Mapped[str] = mapped_column(
        ForeignKey("activities.id_activity", ondelete="RESTRICT"),
        nullable=False,
    )
    act_staff_id_staff: Mapped[int] = mapped_column(
        ForeignKey("student_staff.id_staff", ondelete="RESTRICT"),
        nullable=False,
    )
    act_staff_attended: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    act_staff_assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    act_staff_attendance_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relaciones unidireccionales: `activities` y `student_staff` no deben depender de `application_call`.
    activity: Mapped[Activity] = relationship()
    student_staff: Mapped[StudentStaff] = relationship()
