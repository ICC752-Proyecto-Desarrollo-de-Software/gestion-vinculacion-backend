from enum import Enum

from pydantic import BaseModel


class FirebaseUserSchema(BaseModel):
    """
    Esquema que representa la información del usuario obtenida desde Firebase.
    """

    uid: str
    email: str
    name: str | None = None


class RoleEnum(str, Enum):
    """Roles disponibles en el sistema según los requerimientos del proyecto."""

    COORDINATOR = "coordinador"
    STUDENT_STAFF = "laborante"


class UserResponse(BaseModel):
    """
    Esquema devuelto por GET /api/auth/verify tras validar el token de Firebase.
    Indica la identidad y el rol asignado al usuario.
    """

    email: str
    name: str | None = None
    role: RoleEnum
