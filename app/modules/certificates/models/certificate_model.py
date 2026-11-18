"""Modelo ORM de la tabla `certificates`.

Registra las constancias oficiales emitidas a los laborantes, almacenando su folio único
de autenticidad, el total de horas acreditadas y el snapshot de actividades validadas
al momento de la emisión.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.student_staff.models.student_staff_model import StudentStaff


class Certificate(Base):
    """Constancia de participación emitida a un laborante.

    Attributes:
        id_certificate (int): Identificador único de la constancia.
        cert_folio (str): Folio único de autenticidad (ej. UFRO-DVT-2026-A1B2C3D4).
        cert_id_staff (int): Vínculo con el laborante titular de la constancia.
        cert_total_hours (float): Total de horas validadas acreditadas al emitir.
        cert_total_activities (int): Cantidad de actividades validadas consideradas.
        cert_activities_snapshot (list[dict[str, Any]]): Detalle congelado de actividades al emitir.
        cert_issued_at (datetime): Fecha y hora de emisión de la constancia.
        student_staff (StudentStaff): Laborante titular del documento.
    """

    __tablename__ = "certificates"

    id_certificate: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    cert_folio: Mapped[str] = mapped_column(
        String(40), nullable=False, unique=True, index=True
    )
    cert_id_staff: Mapped[int] = mapped_column(
        ForeignKey("student_staff.id_staff", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    cert_total_hours: Mapped[float] = mapped_column(Float, nullable=False)
    cert_total_activities: Mapped[int] = mapped_column(Integer, nullable=False)
    cert_activities_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    cert_issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relación unidireccional hacia StudentStaff para mantener el aislamiento de módulos.
    student_staff: Mapped[StudentStaff] = relationship()
