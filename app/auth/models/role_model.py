"""Modelo ORM de la tabla `roles`.

Define los roles del sistema utilizados para el control de acceso basado en roles (RBAC).
"""

from typing import TYPE_CHECKING, Any

from sqlalchemy import Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base

if TYPE_CHECKING:
    from app.auth.models.user_model import User


class Role(Base):
    """Rol asignable a los usuarios del sistema.

    Attributes:
        id_role (int): Identificador único del rol.
        role_type (str): Tipo de rol dentro del sistema {coordinacion; laborante; administrador}.
        role_privileges (dict | None): Detalle de los permisos del rol {editar, eliminar, leer, etc.}.
        users (list[User]): Usuarios que tienen asignado el rol.
    """

    __tablename__ = "roles"

    id_role: Mapped[int] = mapped_column(Integer, primary_key=True)
    role_type: Mapped[str] = mapped_column(String(30), nullable=False)
    role_privileges: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    users: Mapped[list[User]] = relationship(back_populates="role")
