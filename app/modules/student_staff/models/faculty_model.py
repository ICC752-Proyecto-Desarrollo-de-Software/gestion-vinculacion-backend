"""Modelo ORM de la tabla `faculties`.

Define las facultades de la universidad a las que pertenecen las carreras.
"""

from typing import TYPE_CHECKING

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.student_staff.models.degree_model import Degree


class Faculty(Base):
    """Facultad de la universidad.

    Attributes:
        id_faculty (int): Identificador de la facultad.
        faculty_name (str): Nombre formal de la facultad (único). Ej: Facultad de Ingeniería y Ciencias.
        faculty_alias (str | None): Abreviación del nombre de la facultad (única). Ej: FICA.
        degrees (list[Degree]): Carreras que pertenecen a la facultad.
    """

    __tablename__ = "faculties"

    id_faculty: Mapped[int] = mapped_column(Integer, primary_key=True)
    faculty_name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    faculty_alias: Mapped[str | None] = mapped_column(
        String(50), nullable=True, unique=True
    )

    degrees: Mapped[list[Degree]] = relationship(back_populates="faculty")
