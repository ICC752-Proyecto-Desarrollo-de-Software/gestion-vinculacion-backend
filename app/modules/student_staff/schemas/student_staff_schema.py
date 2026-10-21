"""Esquemas Pydantic para el módulo student_staff."""

from pydantic import BaseModel, ConfigDict


class StudentStaffBase(BaseModel):
    """Esquema base de laborante."""

    model_config = ConfigDict(from_attributes=True)
