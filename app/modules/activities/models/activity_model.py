"""Modelo ORM de la tabla `activities`.

Cada actividad existe en dos lados: un evento en Google Calendar y una fila en PostgreSQL.
PostgreSQL es la fuente de verdad de los datos almacenados en ambos lados (id y fechas).
El título (`summary`), la descripción, la ubicación y la fecha de creación viven solo en Google Calendar.
"""

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.auth.models.coordinator_model import Coordinator


class ActivityType(StrEnum):
    """Tipos de actividad de vinculación."""

    TALK = "charla"
    FAIR = "feria"
    VOCATIONAL_WORKSHOP = "taller_vocacional"
    PANEL = "conversatorio"
    INTERNSHIP = "pasantia"
    OTHER = "otros"


class ActivityStatus(StrEnum):
    """Estados del ciclo de vida de una actividad."""

    SCHEDULED = "programada"
    FINISHED = "finalizada"
    CANCELLED = "cancelada"


# isort: split
try:
    from app.models import Base
except ImportError:
    from app.core.database.base import Base


class Activity(Base):
    """Actividad de vinculación (fila espejo de un evento de Google Calendar).

    Attributes:
        id_activity (str): Identificador de la actividad; es el id del evento generado por Google Calendar.
        activity_start_datetime (datetime): Fecha y hora de inicio de la actividad.
        activity_end_datetime (datetime): Fecha y hora de término de la actividad (posterior a la de inicio).
        activity_type (ActivityType): Tipo de actividad {charla; feria; taller_vocacional; conversatorio; pasantia; otros}.
        activity_status (ActivityStatus): Estado actual de la actividad {programada; finalizada; cancelada}.
        activity_hourly_payment (int | None): Valor en CLP que se paga al laborante por cada hora de trabajo en la actividad.
        activity_id_coordinator (int): Vínculo con el coordinador responsable de la actividad.
        coordinator (Coordinator): Coordinador responsable de la actividad.
    """

    __tablename__ = "activities"
    __table_args__ = (
        CheckConstraint(
            "activity_end_datetime > activity_start_datetime",
            name="activity_datetime_range_valid",
        ),
        CheckConstraint(
            "activity_hourly_payment >= 0", name="activity_hourly_payment_non_negative"
        ),
    )

    # Mismo valor que el id del evento en Google Calendar: enlaza ambos lados.
    id_activity: Mapped[str] = mapped_column(String(1024), primary_key=True)
    activity_start_datetime: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    activity_end_datetime: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # ENUM nativo de PostgreSQL; `values_callable` persiste los valores ("charla") y no los nombres ("TALK").
    activity_type: Mapped[ActivityType] = mapped_column(
        Enum(
            ActivityType,
            name="activity_type",
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
    )
    activity_status: Mapped[ActivityStatus] = mapped_column(
        Enum(
            ActivityStatus,
            name="activity_status",
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
        default=ActivityStatus.SCHEDULED,
        server_default=ActivityStatus.SCHEDULED.value,
    )
    activity_hourly_payment: Mapped[int | None] = mapped_column(Integer, nullable=True)
    activity_id_coordinator: Mapped[int] = mapped_column(
        ForeignKey("coordinators.id_coordinator", ondelete="RESTRICT"),
        nullable=False,
    )
    # TODO: agregar `activity_id_school` (INT NULL, FK a `schools.id_school`, ON DELETE RESTRICT)
    # y su relación cuando exista el modelo `School`; ver sección 3.1 del documento de modelos.

    # Relación unidireccional: `auth` no debe depender de módulos de negocio (ver auth.md).
    coordinator: Mapped[Coordinator] = relationship()
