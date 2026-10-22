"""Modelo ORM de la tabla `application_calls`.

Cada convocatoria pertenece a una única actividad (relación 1:1).
Los destinatarios son carreras y se guardan en `application_call_degrees`.
Al abrir la convocatoria, los laborantes elegibles se calculan solo para enviar el correo:
no se guarda una fila por invitado.
Los cupos (RN-02, RF-12) quedan fuera del modelo.
"""

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.modules.activities.models.activity_model import Activity
    from app.modules.application_call.models.application_call_degree_model import (
        ApplicationCallDegree,
    )
    from app.modules.application_call.models.call_application_model import (
        CallApplication,
    )


class CallStatus(StrEnum):
    """Estados de una convocatoria."""

    OPEN = "abierta"
    CLOSED = "cerrada"


class ApplicationCall(Base):
    """Convocatoria de laborantes para una actividad (1:1 con actividad).

    Attributes:
        id_call (int): Identificador de la convocatoria.
        call_id_activity (str): Vínculo con la actividad convocada (único).
        call_status (CallStatus): Estado de la convocatoria {abierta; cerrada}. Solo las abiertas son visibles para los laborantes.
        call_created_at (datetime): Fecha y hora de creación de la convocatoria.
        activity (Activity): Actividad convocada.
        degrees (list[ApplicationCallDegree]): Carreras destinatarias. Si no hay filas, pueden postular todas las carreras.
        applications (list[CallApplication]): Respuestas de los laborantes a la convocatoria.
    """

    __tablename__ = "application_calls"

    id_call: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Al eliminar la actividad se elimina también su convocatoria.
    call_id_activity: Mapped[str] = mapped_column(
        ForeignKey("activities.id_activity", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    # ENUM nativo de PostgreSQL; `values_callable` persiste los valores ("abierta") y no los nombres ("OPEN").
    call_status: Mapped[CallStatus] = mapped_column(
        Enum(
            CallStatus,
            name="call_status",
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
        default=CallStatus.OPEN,
        server_default=CallStatus.OPEN.value,
    )
    call_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relación unidireccional: `activities` no debe depender de `application_call`.
    activity: Mapped[Activity] = relationship()
    degrees: Mapped[list[ApplicationCallDegree]] = relationship(
        back_populates="call",
        passive_deletes=True,
    )
    applications: Mapped[list[CallApplication]] = relationship(
        back_populates="call",
        passive_deletes=True,
    )
