"""Modelo ORM de la tabla `application_call_degrees`.

Carreras destinatarias de una convocatoria: sus laborantes están habilitados para postular.
Si una convocatoria no tiene filas en esta tabla, pueden postular todas las carreras.
Si el coordinador elige una facultad, se guardan todas sus carreras.
"""

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.application_call.models.application_call_model import (
        ApplicationCall,
    )
    from app.modules.student_staff.models.degree_model import Degree


class ApplicationCallDegree(Base):
    """Carrera destinataria de una convocatoria (PK compuesta, sin id sustituto).

    Attributes:
        call_degree_id_call (int): Vínculo con la convocatoria.
        call_degree_id_degree (int): Vínculo con la carrera habilitada para postular.
        call (ApplicationCall): Convocatoria a la que pertenece la carrera destinataria.
        degree (Degree): Carrera habilitada para postular.
    """

    __tablename__ = "application_call_degrees"

    # Al eliminar la convocatoria se eliminan también sus carreras destinatarias.
    call_degree_id_call: Mapped[int] = mapped_column(
        ForeignKey("application_calls.id_call", ondelete="CASCADE"),
        primary_key=True,
    )
    call_degree_id_degree: Mapped[int] = mapped_column(
        ForeignKey("degrees.id_degree", ondelete="RESTRICT"),
        primary_key=True,
    )

    call: Mapped[ApplicationCall] = relationship(back_populates="degrees")
    # Relación unidireccional: `student_staff` no debe depender de `application_call`.
    degree: Mapped[Degree] = relationship()
