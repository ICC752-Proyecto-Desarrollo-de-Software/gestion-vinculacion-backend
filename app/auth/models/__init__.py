"""Modelos ORM del módulo `auth`.

Importa todos los modelos del módulo para registrarlos en `Base.metadata`.
"""

from app.auth.models.coordinator_model import Coordinator
from app.auth.models.role_model import Role
from app.auth.models.user_model import User

__all__ = ["Coordinator", "Role", "User"]
