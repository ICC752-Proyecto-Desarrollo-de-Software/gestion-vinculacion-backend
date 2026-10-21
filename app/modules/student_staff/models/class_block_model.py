"""Modelo ORM de la tabla `class_blocks`.

Cada registro es un bloque de clase ocupado del laborante, obtenido al procesar su horario académico.
La disponibilidad horaria se deriva por diferencia con estos bloques.
"""

from datetime import time
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, SmallInteger, String, Time
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.student_staff.models.academic_schedule_model import (
        AcademicSchedule,
    )


class ClassBlock(Base):
    """Bloque de clase ocupado de un laborante.

    Attributes:
        id_block (int): Identificador único del bloque de clase.
        block_id_schedule (int): Vínculo con el horario académico del laborante.
        block_subject_name (str): Nombre de la asignatura del bloque.
        block_subject_code (str): Código de la asignatura del bloque.
        block_start_time (time): Hora de inicio del bloque.
        block_end_time (time): Hora de término del bloque (posterior a la de inicio).
        block_weekday (int): Día de la semana del bloque según ISO 8601 {1: Lunes; ...; 7: Domingo}.
        schedule (AcademicSchedule): Horario académico al que pertenece el bloque.
    """

    __tablename__ = "class_blocks"
    __table_args__ = (
        CheckConstraint(
            "block_end_time > block_start_time", name="block_time_range_valid"
        ),
        CheckConstraint("block_weekday BETWEEN 1 AND 7", name="block_weekday_valid"),
    )

    id_block: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Al eliminar el horario se eliminan también sus bloques.
    block_id_schedule: Mapped[int] = mapped_column(
        ForeignKey("academic_schedules.id_schedule", ondelete="CASCADE"),
        nullable=False,
    )
    block_subject_name: Mapped[str] = mapped_column(String(100), nullable=False)
    block_subject_code: Mapped[str] = mapped_column(String(10), nullable=False)
    block_start_time: Mapped[time] = mapped_column(Time, nullable=False)
    block_end_time: Mapped[time] = mapped_column(Time, nullable=False)
    block_weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    schedule: Mapped[AcademicSchedule] = relationship(back_populates="class_blocks")
