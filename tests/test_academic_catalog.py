"""Pruebas unitarias para el catálogo académico (facultades y carreras).

Valida esquemas Pydantic, lógica del servicio y endpoints de la API /api/academic.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.main import app
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.schemas.academic_schema import (
    DegreeResponse,
    FacultyResponse,
)
from app.modules.student_staff.services.academic_service import AcademicService


def test_faculty_response_schema():
    """Valida la creación y tipos de campos en FacultyResponse."""
    faculty = FacultyResponse(
        id_faculty=1,
        faculty_name="Facultad de Ingeniería y Ciencias",
        faculty_alias="FICA",
    )
    assert faculty.id_faculty == 1
    assert faculty.faculty_name == "Facultad de Ingeniería y Ciencias"
    assert faculty.faculty_alias == "FICA"


def test_degree_response_schema():
    """Valida la creación y tipos de campos en DegreeResponse."""
    degree = DegreeResponse(
        id_degree=10,
        degree_name="Ingeniería Civil Informática",
        id_faculty=1,
        faculty_name="Facultad de Ingeniería y Ciencias",
        faculty_alias="FICA",
    )
    assert degree.id_degree == 10
    assert degree.degree_name == "Ingeniería Civil Informática"
    assert degree.id_faculty == 1
    assert degree.faculty_name == "Facultad de Ingeniería y Ciencias"
    assert degree.faculty_alias == "FICA"


def test_academic_service_dto_builders():
    """Valida los métodos privados constructores de DTO en AcademicService."""
    service = AcademicService(session=AsyncMock())

    faculty = Faculty(
        id_faculty=1,
        faculty_name="Facultad de Medicina",
        faculty_alias="FACMED",
    )
    faculty_dto = service._build_faculty_response(faculty)
    assert faculty_dto.id_faculty == 1
    assert faculty_dto.faculty_name == "Facultad de Medicina"
    assert faculty_dto.faculty_alias == "FACMED"

    degree = Degree(
        id_degree=5,
        degree_name="Medicina",
        degree_id_faculty=1,
    )
    degree.faculty = faculty

    degree_dto = service._build_degree_response(degree)
    assert degree_dto.id_degree == 5
    assert degree_dto.degree_name == "Medicina"
    assert degree_dto.id_faculty == 1
    assert degree_dto.faculty_name == "Facultad de Medicina"
    assert degree_dto.faculty_alias == "FACMED"


@pytest.mark.anyio
async def test_academic_service_validate_faculty_exists_not_found():
    """Valida que _validate_faculty_exists lance 404 cuando la facultad no existe."""
    mock_session = AsyncMock()
    service = AcademicService(session=mock_session)

    with patch(
        "app.modules.student_staff.repositories.academic_repository.get_faculty_by_id",
        new_callable=AsyncMock,
    ) as mock_get_faculty:
        mock_get_faculty.return_value = None

        with pytest.raises(HTTPException) as exc_info:
            await service._validate_faculty_exists(9999)

        assert exc_info.value.status_code == 404
        assert "9999 no existe" in exc_info.value.detail


def test_list_faculties_endpoint():
    """Valida el endpoint GET /api/academic/faculties."""
    mock_db = AsyncMock()
    expected_faculties = [
        FacultyResponse(
            id_faculty=1,
            faculty_name="Facultad de Ciencias Agropecuarias y Medioambiente",
            faculty_alias="FCAM",
        ),
        FacultyResponse(
            id_faculty=2,
            faculty_name="Facultad de Ingeniería y Ciencias",
            faculty_alias="FICA",
        ),
    ]

    with patch(
        "app.modules.student_staff.services.academic_service.AcademicService.list_faculties",
        new_callable=AsyncMock,
    ) as mock_list_faculties:
        mock_list_faculties.return_value = expected_faculties
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get("/api/academic/faculties")
            assert response.status_code == 200
            data = response.json()
            assert len(data) == 2
            assert data[0]["faculty_alias"] == "FCAM"
            assert data[1]["faculty_name"] == "Facultad de Ingeniería y Ciencias"
        finally:
            app.dependency_overrides.clear()


def test_list_degrees_endpoint_all():
    """Valida el endpoint GET /api/academic/degrees sin filtro."""
    mock_db = AsyncMock()
    expected_degrees = [
        DegreeResponse(
            id_degree=1,
            degree_name="Agronomía",
            id_faculty=1,
            faculty_name="Facultad de Ciencias Agropecuarias y Medioambiente",
            faculty_alias="FCAM",
        ),
        DegreeResponse(
            id_degree=2,
            degree_name="Ingeniería Civil Informática",
            id_faculty=2,
            faculty_name="Facultad de Ingeniería y Ciencias",
            faculty_alias="FICA",
        ),
    ]

    with patch(
        "app.modules.student_staff.services.academic_service.AcademicService.list_degrees",
        new_callable=AsyncMock,
    ) as mock_list_degrees:
        mock_list_degrees.return_value = expected_degrees
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get("/api/academic/degrees")
            assert response.status_code == 200
            data = response.json()
            assert len(data) == 2
            assert data[0]["degree_name"] == "Agronomía"
            assert data[1]["degree_name"] == "Ingeniería Civil Informática"
            mock_list_degrees.assert_called_once_with(faculty_id=None)
        finally:
            app.dependency_overrides.clear()


def test_list_degrees_endpoint_filter_by_faculty():
    """Valida el endpoint GET /api/academic/degrees?faculty_id=2 con filtro exitoso."""
    mock_db = AsyncMock()
    expected_degrees = [
        DegreeResponse(
            id_degree=2,
            degree_name="Ingeniería Civil Informática",
            id_faculty=2,
            faculty_name="Facultad de Ingeniería y Ciencias",
            faculty_alias="FICA",
        )
    ]

    with patch(
        "app.modules.student_staff.services.academic_service.AcademicService.list_degrees",
        new_callable=AsyncMock,
    ) as mock_list_degrees:
        mock_list_degrees.return_value = expected_degrees
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get("/api/academic/degrees?faculty_id=2")
            assert response.status_code == 200
            data = response.json()
            assert len(data) == 1
            assert data[0]["id_degree"] == 2
            assert data[0]["faculty_alias"] == "FICA"
            mock_list_degrees.assert_called_once_with(faculty_id=2)
        finally:
            app.dependency_overrides.clear()


def test_list_degrees_endpoint_faculty_not_found():
    """Valida que GET /api/academic/degrees?faculty_id=999 retorne 404 cuando la facultad no existe."""
    mock_db = AsyncMock()

    with patch(
        "app.modules.student_staff.services.academic_service.AcademicService.list_degrees",
        new_callable=AsyncMock,
    ) as mock_list_degrees:
        mock_list_degrees.side_effect = HTTPException(
            status_code=404,
            detail="La facultad con id 999 no existe en el sistema.",
        )
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get("/api/academic/degrees?faculty_id=999")
            assert response.status_code == 404
            assert (
                response.json()["detail"]
                == "La facultad con id 999 no existe en el sistema."
            )
        finally:
            app.dependency_overrides.clear()
