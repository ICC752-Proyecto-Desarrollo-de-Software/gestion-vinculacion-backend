"""Modelos ORM del módulo `student_staff`.

Importa todos los modelos del módulo para registrarlos en `Base.metadata`.
"""

from app.modules.student_staff.models.academic_schedule_model import AcademicSchedule
from app.modules.student_staff.models.class_block_model import ClassBlock
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)

__all__ = [
    "AcademicSchedule",
    "ClassBlock",
    "Degree",
    "Faculty",
    "StaffStatus",
    "StudentStaff",
]
