"""Modelo ORM de la tabla `student_staff`.

Extensión 1:1 de `users` para los usuarios con perfil de laborante.
La fila se crea al registrar el perfil del laborante; si no existe, su estado es `sin_perfil`.
"""

from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import Date, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.auth.models.user_model import User
    from app.modules.student_staff.models.academic_schedule_model import (
        AcademicSchedule,
    )
    from app.modules.student_staff.models.degree_model import Degree


class StaffStatus(StrEnum):
    """Estados persistidos del perfil de un laborante.

    `sin_perfil` no se almacena: corresponde a la ausencia de fila en `student_staff`.
    """

    PENDING = "pendiente"
    APPROVED = "aprobado"
    REJECTED = "rechazado"


class StudentStaff(Base):
    """Laborante del sistema (extensión 1:1 de usuario).

    Attributes:
        id_staff (int): Identificador del laborante.
        staff_id_user (int): Vínculo con el id de usuario (único).
        staff_rut (str): RUT del laborante (único), normalizado sin puntos y con guion. Ej: 12345678-9.
        staff_birth_date (date): Fecha de nacimiento del laborante.
        staff_enrollment_number (str): Número de matrícula UFRO (único). Sus dos últimos dígitos indican el año de ingreso.
        staff_status (StaffStatus): Estado actual del laborante {pendiente; aprobado; rechazado}.
        staff_id_degree (int): Vínculo con la carrera del laborante. La facultad se obtiene a través de la carrera.
        user (User): Usuario asociado al laborante.
        degree (Degree): Carrera del laborante.
        schedules (list[AcademicSchedule]): Horarios académicos subidos por el laborante.
    """

    __tablename__ = "student_staff"

    id_staff: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Al eliminar el usuario se elimina también su extensión de laborante.
    staff_id_user: Mapped[int] = mapped_column(
        ForeignKey("users.id_user", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    staff_rut: Mapped[str] = mapped_column(String(12), nullable=False, unique=True)
    staff_birth_date: Mapped[date] = mapped_column(Date, nullable=False)
    staff_enrollment_number: Mapped[str] = mapped_column(
        String(20), nullable=False, unique=True
    )
    # ENUM nativo de PostgreSQL; `values_callable` persiste los valores ("pendiente") y no los nombres ("PENDING").
    staff_status: Mapped[StaffStatus] = mapped_column(
        Enum(
            StaffStatus,
            name="staff_status",
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
        default=StaffStatus.PENDING,
        server_default=StaffStatus.PENDING.value,
    )
    staff_id_degree: Mapped[int] = mapped_column(
        ForeignKey("degrees.id_degree", ondelete="RESTRICT"),
        nullable=False,
    )

    # Relación unidireccional: `auth` no debe depender de módulos de negocio (ver auth.md).
    user: Mapped[User] = relationship()
    degree: Mapped[Degree] = relationship(back_populates="student_staff")
    schedules: Mapped[list[AcademicSchedule]] = relationship(
        back_populates="student_staff",
        passive_deletes=True,
    )
