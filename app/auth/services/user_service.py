"""Servicio de gestión y consulta de usuarios.
Contiene las operaciones para determinar roles, permisos e información
de usuarios del sistema.
"""

from app.auth.schemas.auth_schema import RoleEnum
from app.core.config import settings

def get_role_by_email(email: str) -> RoleEnum:
    """Obtiene el rol asignado a un usuario a partir de su correo electrónico.

    Consulta el rol que le corresponde al usuario. Actualmente opera como
    un placeholder basado en el dominio del correo institucional (@ufrontera.cl)
    mientras se integra la consulta a la base de datos persistente.

    Args:
        email (str): Dirección de correo electrónico del usuario autenticado.

    Returns:
        RoleEnum: Rol asignado al usuario (RoleEnum.COORDINATOR para correos
            institucionales o RoleEnum.STUDENT_STAFF para otros).
    """

    if email.endswith(settings.COORDINATOR_VALID_EMAIL):
        return RoleEnum.COORDINATOR

    if email.endswith(settings.STUDENT_STAFF_VALID_EMAIL):
        if not student_staff_exist(email):
            create_student_staff(email)

        return RoleEnum.STUDENT_STAFF

    return None

def student_staff_exist(email: str) -> bool:
    """Verifica si un usuario con el correo electrónico proporcionado existe en la base de datos.

    Actualmente, esta función es un placeholder que siempre devuelve True.
    En una implementación futura, se integrará con la base de datos para
    realizar la verificación real.

    Args:
        email (str): Dirección de correo electrónico del usuario a verificar.

    Returns:
        bool: True si el usuario existe, False en caso contrario.
    """
    return True

def create_student_staff(email: str) -> None:
    """Crea un nuevo registro inicial de usuario en la base de datos.

    Actualmente, esta función es un placeholder que no realiza ninguna acción.
    En una implementación futura, se integrará con la base de datos para
    crear el registro del usuario.

    Args:
        email (str): Dirección de correo electrónico del usuario a crear.
    """
    pass
