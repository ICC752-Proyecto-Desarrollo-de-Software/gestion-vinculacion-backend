"""Pruebas unitarias para la lógica de negocio en StaffService.

Valida la recuperación y mapeo de perfiles de laborantes con sus entidades
relacionadas (User, Degree, Faculty) y el filtrado por estados mediante el repositorio.
"""

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from app.auth.models.user_model import User
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.modules.student_staff.schemas.student_staff_schema import StaffProfileStatus
from app.modules.student_staff.services.student_staff_service import StaffService


@pytest.mark.anyio
async def test_staff_service_get_all_staff() -> None:
    """Valida que StaffService.get_all_staff llame al repositorio y mapee a StaffProfileResponse."""
    mock_session = AsyncMock()
    mock_faculty = Faculty(
        id_faculty=1,
        faculty_name="Facultad de Ingeniería",
        faculty_alias="FICA",
    )
    mock_degree = Degree(
        id_degree=1,
        degree_name="Ingeniería Informática",
        degree_id_faculty=1,
    )
    mock_degree.faculty = mock_faculty

    mock_user = User(
        id_user=10,
        user_email="laborante@ufro.cl",
        user_name="Juan",
        user_lastname="Pérez",
        user_phone="+56911111111",
    )

    mock_staff = StudentStaff(
        id_staff=1,
        staff_id_user=10,
        staff_rut="12345678-9",
        staff_birth_date=date(2000, 1, 1),
        staff_enrollment_number="20200001",
        staff_status=StaffStatus.APPROVED,
        staff_id_degree=1,
    )
    mock_staff.user = mock_user
    mock_staff.degree = mock_degree

    with patch(
        "app.modules.student_staff.repositories.student_staff_repository.get_all_staff",
        new_callable=AsyncMock,
    ) as mock_repo_get_all:
        mock_repo_get_all.return_value = [mock_staff]

        service = StaffService(mock_session)
        result = await service.get_all_staff(statuses=[StaffStatus.APPROVED])

        mock_repo_get_all.assert_called_once_with(
            mock_session, statuses=[StaffStatus.APPROVED]
        )
        assert len(result) == 1
        assert result[0].id_staff == 1
        assert result[0].user_email == "laborante@ufro.cl"
        assert result[0].status == StaffProfileStatus.APPROVED
        assert result[0].degree is not None
        assert result[0].degree.degree_name == "Ingeniería Informática"
        assert result[0].degree.faculty_alias == "FICA"
