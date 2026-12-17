"""Modelo ORM de la tabla `degrees`.

Define las carreras universitarias, cada una asociada a una facultad.
"""

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.student_staff.models.faculty_model import Faculty
    from app.modules.student_staff.models.student_staff_model import StudentStaff


class Degree(Base):
    """Carrera universitaria.

    Attributes:
        id_degree (int): Identificador de la carrera.
        degree_name (str): Nombre formal de la carrera (único). Ej: Ingeniería Civil Informática.
        degree_id_faculty (int): Vínculo con la facultad a la cual pertenece la carrera.
        faculty (Faculty): Facultad a la cual pertenece la carrera.
        student_staff (list[StudentStaff]): Laborantes que cursan la carrera.
    """

    __tablename__ = "degrees"

    id_degree: Mapped[int] = mapped_column(Integer, primary_key=True)
    degree_name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    degree_id_faculty: Mapped[int] = mapped_column(
        ForeignKey("faculties.id_faculty", ondelete="RESTRICT"),
        nullable=False,
    )

    faculty: Mapped[Faculty] = relationship(back_populates="degrees")
    student_staff: Mapped[list[StudentStaff]] = relationship(back_populates="degree")
