from datetime import date
from enum import Enum
from typing import Optional

from pydantic import BaseModel

class FirebaseUserSchema(BaseModel):
    """
    Esquema que representa la información del usuario obtenida desde Firebase.
    """
    uid: str
    email: str
    name: Optional[str] = None

class RoleEnum(str, Enum):
    """Roles disponibles en el sistema según los requerimientos del proyecto."""
    COORDINATOR = "coordinador"
    STUDENT_STAFF = "laborante"


class StudentStatusEnum(str, Enum):
    """
    Estados posibles para la cuenta de un estudiante laborante:
    - SIN_PERFIL: Ingresó por primera vez y aún no completa sus datos.
    - PENDIENTE: Completó el formulario de perfil y está en revisión.
    - APROBADO: Aprobado por el coordinador, tiene acceso completo.
    - RECHAZADO: Rechazado por el coordinador.
    """
    WITHOUT_PROFILE = "sin_perfil"
    PENDING = "pendiente"
    APPROVED = "aprobado"
    REJECTED = "rechazado"


class UserResponse(BaseModel):
    """
    Esquema devuelto por GET /api/auth/me tras validar el token de Firebase.
    Indica la identidad, el rol asignado y el estado actual de la cuenta.
    """
    email: str
    name: Optional[str] = None
    role: RoleEnum
    status: Optional[StudentStatusEnum] = None


class StudentProfileCreate(BaseModel):
    """
    Esquema para registrar el perfil del estudiante laborante.
    Coincide con los campos diseñados en los wireframes de UX:
    - Pantalla 1: Datos personales (nombre completo, rut, fecha de nacimiento, teléfono)
    - Pantalla 2: Datos académicos (número de matrícula, facultad, carrera)
    """
    # Datos personales
    full_name: str
    rut: str
    birth_date: date
    phone: str

    # Datos académicos UFRO
    enrollment_number: str
    faculty: str
    career: str


class StudentStatusUpdate(BaseModel):
    """
    Esquema utilizado por el coordinador para aprobar o rechazar a un estudiante.
    """
    status: StudentStatusEnum
