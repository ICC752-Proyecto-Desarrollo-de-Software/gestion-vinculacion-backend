"""Modelo ORM de la tabla `users`.

Define la entidad base de usuario. Los perfiles específicos (coordinadores, laborantes)
se modelan como extensiones 1:1 que referencian `users.id_user`.
"""

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.auth.models.coordinator_model import Coordinator
    from app.auth.models.role_model import Role


class User(Base):
    """Usuario del sistema.

    Attributes:
        id_user (int): Identificador del usuario.
        user_name (str): Nombre del usuario.
        user_lastname (str): Apellido(s) del usuario.
        user_email (str): Correo electrónico institucional del usuario (único). Debe ser @ufromail.cl o @ufrontera.cl
        user_phone (str | None): Número de contacto del usuario.
        user_id_role (int): Vínculo con el rol asignado.
        user_password_hash (str | None): Contraseña hasheada del usuario. Es nula para
            usuarios que se autentican con Google (Firebase).
        role (Role): Rol asignado al usuario.
        coordinator (Coordinator | None): Extensión de coordinador, si corresponde.
    """

    __tablename__ = "users"

    id_user: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_name: Mapped[str] = mapped_column(String(120), nullable=False)
    user_lastname: Mapped[str] = mapped_column(String(120), nullable=False)
    user_email: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    user_phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    user_id_role: Mapped[int] = mapped_column(
        ForeignKey("roles.id_role", ondelete="RESTRICT"),
        nullable=False,
    )
    user_password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    role: Mapped[Role] = relationship(back_populates="users")
    coordinator: Mapped[Coordinator | None] = relationship(
        back_populates="user",
        uselist=False,
        passive_deletes=True,
    )
