"""Modelo ORM de la tabla `coordinators`.

Extensión 1:1 de `users` para los usuarios con perfil de coordinador.
"""

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.auth.models.user_model import User


class Coordinator(Base):
    """Coordinador del sistema (extensión 1:1 de usuario).

    Attributes:
        id_coordinador (int): Identificador del coordinador.
        coordinador_id_user (int): Vínculo con el id de usuario (único).
        user (User): Usuario asociado al coordinador.
    """

    __tablename__ = "coordinators"

    id_coordinador: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Al eliminar el usuario se elimina también su extensión de coordinador.
    coordinador_id_user: Mapped[int] = mapped_column(
        ForeignKey("users.id_user", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    user: Mapped[User] = relationship(back_populates="coordinator")
