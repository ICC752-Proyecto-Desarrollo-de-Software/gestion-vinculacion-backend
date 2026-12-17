"""Repositorios del módulo student_staff."""

from app.modules.student_staff.repositories.student_staff_repository import (
    create_staff_profile,
    create_staff_user,
    get_degree_by_id,
    get_role_by_type,
    get_staff_by_email,
    get_staff_by_enrollment,
    get_staff_by_id,
    get_staff_by_rut,
    get_staff_by_user_id,
    get_user_by_email,
    update_staff_status,
)

__all__ = [
    "create_staff_profile",
    "create_staff_user",
    "get_degree_by_id",
    "get_role_by_type",
    "get_staff_by_email",
    "get_staff_by_enrollment",
    "get_staff_by_id",
    "get_staff_by_rut",
    "get_staff_by_user_id",
    "get_user_by_email",
    "update_staff_status",
]
