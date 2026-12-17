"""Modelo ORM de la tabla `academic_schedules`.

Registra cada carga semestral del horario académico de un laborante.
El Excel del horario no se almacena: se procesa, se transforma en registros de `class_blocks` y se descarta.
Una nueva carga del mismo semestre reemplaza los bloques existentes.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.student_staff.models.class_block_model import ClassBlock
    from app.modules.student_staff.models.student_staff_model import StudentStaff


class AcademicSchedule(Base):
    """Horario académico semestral de un laborante.

    Attributes:
        id_schedule (int): Identificador único del horario.
        schedule_id_staff (int): Vínculo con el laborante dueño del horario subido.
        schedule_semester (int): Número del semestre del horario {1: primer semestre; 2: segundo semestre}.
        schedule_year (int): Año del horario. Ej: 2026.
        schedule_uploaded_at (datetime): Fecha y hora en que se subió el horario académico.
        schedule_comments (str | None): Comentarios extra respecto del horario del laborante.
        student_staff (StudentStaff): Laborante dueño del horario.
        class_blocks (list[ClassBlock]): Bloques de clase obtenidos al procesar el horario.
    """

    __tablename__ = "academic_schedules"
    # Un laborante tiene a lo más un horario por semestre de cada año.
    __table_args__ = (
        UniqueConstraint("schedule_id_staff", "schedule_year", "schedule_semester"),
        CheckConstraint("schedule_semester IN (1, 2)", name="schedule_semester_valid"),
    )

    id_schedule: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Al eliminar el laborante se eliminan también sus horarios.
    schedule_id_staff: Mapped[int] = mapped_column(
        ForeignKey("student_staff.id_staff", ondelete="CASCADE"),
        nullable=False,
    )
    schedule_semester: Mapped[int] = mapped_column(Integer, nullable=False)
    schedule_year: Mapped[int] = mapped_column(Integer, nullable=False)
    schedule_uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    schedule_comments: Mapped[str | None] = mapped_column(Text, nullable=True)

    student_staff: Mapped[StudentStaff] = relationship(back_populates="schedules")
    class_blocks: Mapped[list[ClassBlock]] = relationship(
        back_populates="schedule",
        passive_deletes=True,
    )
