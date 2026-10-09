"""Servicio de gestión y consulta de usuarios.
Contiene las operaciones para determinar roles, permisos e información
de usuarios del sistema.
"""

from app.auth.schemas import RoleEnum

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
    # Ejemplo / Placeholder mientras conectas la BD:
    # return db.query(User).filter(User.email == email).first()
    return RoleEnum.COORDINATOR if email.endswith("@ufrontera.cl") else RoleEnum.STUDENT_STAFF