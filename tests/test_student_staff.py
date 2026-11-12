"""Pruebas unitarias para el módulo student_staff y el desacoplamiento con auth.

Valida esquemas Pydantic, serialización y endpoints del router /api/student-staff.
"""

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.guards.auth_guard import auth_guard, coordinator_guard
from app.auth.models.user_model import User
from app.auth.schemas.auth_schema import FirebaseUserSchema, RoleEnum, UserResponse
from app.core.database.session import get_db
from app.main import app
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.modules.student_staff.schemas.student_staff_schema import (
    DegreeInfo,
    StaffProfileCreate,
    StaffProfileResponse,
    StaffProfileStatus,
    StaffStatusUpdate,
)
from app.modules.student_staff.services.student_staff_service import StaffService


@pytest.fixture
def sample_staff_payload():
    """Genera datos de prueba válidos para el registro de un laborante."""
    return StaffProfileCreate(
        rut="12345678-9",
        birth_date=date(2001, 5, 20),
        enrollment_number="20230001",
        id_degree=1,
        phone="+56912345678",
    )


def test_staff_profile_create_schema(sample_staff_payload):
    """Valida la creación y tipos de campos en StaffProfileCreate."""
    assert sample_staff_payload.rut == "12345678-9"
    assert sample_staff_payload.id_degree == 1
    assert sample_staff_payload.birth_date == date(2001, 5, 20)
    assert sample_staff_payload.phone == "+56912345678"


def test_staff_profile_response_schema():
    """Valida la serialización de respuesta StaffProfileResponse con DegreeInfo."""
    degree_info = DegreeInfo(
        id_degree=1,
        degree_name="Ingeniería Civil Informática",
        faculty_name="Facultad de Ingeniería y Ciencias",
        faculty_alias="FICA",
    )
    response = StaffProfileResponse(
        id_staff=10,
        user_email="laborante@ufromail.cl",
        user_name="Juan",
        user_lastname="Pérez",
        status=StaffProfileStatus.APPROVED,
        rut="12345678-9",
        birth_date=date(2000, 1, 1),
        enrollment_number="20220001",
        degree=degree_info,
    )
    assert response.id_staff == 10
    assert response.status == StaffProfileStatus.APPROVED
    assert response.degree.faculty_alias == "FICA"


def test_staff_status_update_schema():
    """Valida el esquema de actualización de estado para coordinadores."""
    update = StaffStatusUpdate(status=StaffProfileStatus.APPROVED)
    assert update.status == StaffProfileStatus.APPROVED
    assert update.status.value == "aprobado"


def test_user_response_without_status():
    """Valida que UserResponse ya no expone el campo de estado de laborante."""
    resp = UserResponse(
        email="test@ufromail.cl",
        name="Test User",
        role=RoleEnum.STUDENT_STAFF,
    )
    assert resp.email == "test@ufromail.cl"
    assert resp.role == RoleEnum.STUDENT_STAFF
    assert not hasattr(resp, "status") or getattr(resp, "status", None) is None


def test_staff_module_status_endpoint():
    """Valida el endpoint de verificación de operatividad del módulo student_staff."""
    client = TestClient(app)
    response = client.get("/api/student-staff/status")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "student_staff" in data["message"]


def test_get_my_staff_profile_endpoint():
    """Valida el endpoint GET /api/student-staff/me usando dependencias simuladas."""
    mock_user = FirebaseUserSchema(
        uid="firebase-uid-123",
        email="laborante@ufromail.cl",
        name="Estudiante Laborante",
    )
    mock_db = AsyncMock()

    expected_response = StaffProfileResponse(
        id_staff=5,
        user_email="laborante@ufromail.cl",
        user_name="Estudiante",
        user_lastname="Laborante",
        status=StaffProfileStatus.PENDING,
        rut="12345678-9",
        birth_date=date(2001, 1, 1),
        enrollment_number="20230001",
    )

    with (
        patch(
            "app.modules.student_staff.services.student_staff_service.StaffService.get_my_profile",
            new_callable=AsyncMock,
        ) as mock_get_profile,
    ):
        mock_get_profile.return_value = expected_response
        app.dependency_overrides[auth_guard] = lambda: mock_user
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get("/api/student-staff/me")
            assert response.status_code == 200
            data = response.json()
            assert data["id_staff"] == 5
            assert data["status"] == "pendiente"
            assert data["user_email"] == "laborante@ufromail.cl"
        finally:
            app.dependency_overrides.clear()


def test_update_staff_status_endpoint():
    """Valida el endpoint PATCH /api/student-staff/{staff_id}/status para coordinadores."""
    mock_coordinator = FirebaseUserSchema(
        uid="coord-123",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )
    mock_db = AsyncMock()

    expected_response = StaffProfileResponse(
        id_staff=8,
        user_email="laborante@ufromail.cl",
        user_name="Laborante",
        status=StaffProfileStatus.APPROVED,
    )

    with (
        patch(
            "app.modules.student_staff.services.student_staff_service.StaffService.update_status",
            new_callable=AsyncMock,
        ) as mock_update_status,
    ):
        mock_update_status.return_value = expected_response
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.patch(
                "/api/student-staff/8/status",
                json={"status": "aprobado"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["id_staff"] == 8
            assert data["status"] == "aprobado"
        finally:
            app.dependency_overrides.clear()


def test_get_all_staff_endpoint_success():
    """Valida el endpoint GET /api/student-staff/ sin filtros para coordinadores."""
    mock_coordinator = FirebaseUserSchema(
        uid="coord-123",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )
    mock_db = AsyncMock()

    mock_staff_list = [
        StaffProfileResponse(
            id_staff=1,
            user_email="laborante1@ufromail.cl",
            user_name="Ana",
            user_lastname="López",
            status=StaffProfileStatus.APPROVED,
            rut="11111111-1",
        ),
        StaffProfileResponse(
            id_staff=2,
            user_email="laborante2@ufromail.cl",
            user_name="Carlos",
            user_lastname="Gómez",
            status=StaffProfileStatus.PENDING,
            rut="22222222-2",
        ),
    ]

    with patch(
        "app.modules.student_staff.services.student_staff_service.StaffService.get_all_staff",
        new_callable=AsyncMock,
    ) as mock_get_all:
        mock_get_all.return_value = mock_staff_list
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get("/api/student-staff/")
            assert response.status_code == 200
            data = response.json()
            assert len(data) == 2
            assert data[0]["id_staff"] == 1
            assert data[0]["status"] == "aprobado"
            assert data[1]["id_staff"] == 2
            assert data[1]["status"] == "pendiente"
            mock_get_all.assert_called_once_with(statuses=None)
        finally:
            app.dependency_overrides.clear()


def test_get_all_staff_endpoint_with_single_status_filter():
    """Valida el endpoint GET /api/student-staff/?status=pendiente con filtro único."""
    mock_coordinator = FirebaseUserSchema(
        uid="coord-123",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )
    mock_db = AsyncMock()

    mock_staff_list = [
        StaffProfileResponse(
            id_staff=2,
            user_email="laborante2@ufromail.cl",
            user_name="Carlos",
            user_lastname="Gómez",
            status=StaffProfileStatus.PENDING,
            rut="22222222-2",
        ),
    ]

    with patch(
        "app.modules.student_staff.services.student_staff_service.StaffService.get_all_staff",
        new_callable=AsyncMock,
    ) as mock_get_all:
        mock_get_all.return_value = mock_staff_list
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get("/api/student-staff/?status=pendiente")
            assert response.status_code == 200
            data = response.json()
            assert len(data) == 1
            assert data[0]["status"] == "pendiente"
            mock_get_all.assert_called_once_with(statuses=[StaffStatus.PENDING])
        finally:
            app.dependency_overrides.clear()


def test_get_all_staff_endpoint_with_multiple_status_filters():
    """Valida el endpoint GET /api/student-staff/?status=pendiente&status=aprobado con múltiples filtros."""
    mock_coordinator = FirebaseUserSchema(
        uid="coord-123",
        email="coordinador@ufrontera.cl",
        name="Coordinador General",
    )
    mock_db = AsyncMock()

    with patch(
        "app.modules.student_staff.services.student_staff_service.StaffService.get_all_staff",
        new_callable=AsyncMock,
    ) as mock_get_all:
        mock_get_all.return_value = []
        app.dependency_overrides[coordinator_guard] = lambda: mock_coordinator
        app.dependency_overrides[get_db] = lambda: mock_db

        try:
            client = TestClient(app)
            response = client.get(
                "/api/student-staff/?status=pendiente&status=aprobado"
            )
            assert response.status_code == 200
            mock_get_all.assert_called_once_with(
                statuses=[StaffStatus.PENDING, StaffStatus.APPROVED]
            )
        finally:
            app.dependency_overrides.clear()


def test_get_all_staff_endpoint_unauthorized():
    """Valida que un usuario sin token reciba 401/403 al intentar listar laborantes."""
    client = TestClient(app)
    response = client.get("/api/student-staff/")
    assert response.status_code in (401, 403)


@pytest.mark.anyio
async def test_staff_service_get_all_staff():
    """Valida que StaffService.get_all_staff llame al repositorio y mapee a StaffProfileResponse."""
    mock_session = AsyncMock()
    mock_faculty = Faculty(
        id_faculty=1, faculty_name="Facultad de Ingeniería", faculty_alias="FICA"
    )
    mock_degree = Degree(
        id_degree=1, degree_name="Ingeniería Informática", degree_id_faculty=1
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


def test_parse_ufro_latin1_html_schedule_preserves_wednesday_and_saturday():
    """Test de regresión: verifica que archivos .xls HTML en latin-1 no pierdan días con tilde."""
    from datetime import time

    from app.modules.student_staff.services.schedule_service import ScheduleService

    html_schedule = """
    <html>
      <body>
        <table>
          <tr>
            <th>Periodo</th>
            <th>Lunes</th>
            <th>Martes</th>
            <th>Miércoles</th>
            <th>Jueves</th>
            <th>Viernes</th>
            <th>Sábado</th>
          </tr>
          <tr>
            <td>3º<br>10:50<br>11:50</td>
            <td>ICC755-1<br>DIS. PROY. ING.<br>LAB. COMP. 102</td>
            <td></td>
            <td>ICC752-1<br>PROY. DES SOFTW<br>LAB. COMP. 102</td>
            <td></td>
            <td></td>
            <td>EXT101-1<br>TALLER SABADO<br>AULA 1</td>
          </tr>
        </table>
      </body>
    </html>
    """.encode("latin-1")

    service = ScheduleService(AsyncMock())
    blocks = service.parse_excel_schedule(html_schedule)

    assert len(blocks) == 3

    weekdays = {b.block_weekday for b in blocks}
    assert weekdays == {1, 3, 6}

    wednesday_block = next(b for b in blocks if b.block_weekday == 3)
    assert wednesday_block.block_subject_code == "ICC752-1"
    assert wednesday_block.block_subject_name == "PROY. DES SOFTW"
    assert wednesday_block.block_start_time == time(10, 50)
    assert wednesday_block.block_end_time == time(11, 50)