from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.application_call.models.application_call_model import (
    ApplicationCall,
    CallStatus,
)
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
    CallApplication,
)
from app.modules.application_call.schemas.application_call_schema import (
    ApplicationCallCreate,
    CallApplicationCreate,
    ConfirmSelectionRequest,
)
from app.modules.application_call.services.application_call_service import (
    ApplicationCallService,
)
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)


@pytest.fixture
def mock_session():
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    return session


@pytest.fixture
def service(mock_session):
    return ApplicationCallService(mock_session)


@pytest.fixture
def firebase_user_student():
    return FirebaseUserSchema(
        uid="student-uid", email="laborante@ufromail.cl", name="Estudiante Laborante"
    )


@pytest.fixture
def fake_activity():
    activity = MagicMock()
    activity.id_activity = "act-001"
    return activity


@pytest.fixture
def fake_call_open():
    call = MagicMock(spec=ApplicationCall)
    call.id_call = 1
    call.call_id_activity = "act-001"
    call.call_status = CallStatus.OPEN
    call.call_created_at = MagicMock()
    call.degrees = []
    return call


@pytest.fixture
def fake_call_closed():
    call = MagicMock(spec=ApplicationCall)
    call.id_call = 2
    call.call_id_activity = "act-002"
    call.call_status = CallStatus.CLOSED
    call.call_created_at = MagicMock()
    call.degrees = []
    return call


@pytest.fixture
def fake_staff_approved():
    staff = MagicMock(spec=StudentStaff)
    staff.id_staff = 10
    staff.staff_id_user = 5
    staff.staff_status = StaffStatus.APPROVED
    staff.staff_id_degree = 1
    staff.user = MagicMock()
    staff.user.user_email = "laborante@ufromail.cl"
    staff.user.user_name = "Estudiante"
    staff.user.user_lastname = "Laborante"
    staff.degree = MagicMock()
    staff.degree.degree_name = "Ing. Civil Informática"
    return staff


@pytest.mark.anyio
async def test_create_call_success(service, mock_session, fake_activity):
    data = ApplicationCallCreate(activity_id="act-001", degree_ids=None)

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=fake_activity)
        mock_repo.get_degrees_by_ids = AsyncMock(return_value=[])
        created_call = MagicMock(spec=ApplicationCall)
        created_call.id_call = 1
        created_call.call_id_activity = "act-001"
        created_call.call_status = CallStatus.OPEN
        created_call.call_created_at = MagicMock()
        created_call.degrees = []
        mock_repo.create_call = AsyncMock(return_value=created_call)
        mock_repo.create_call_degree = AsyncMock()
        mock_repo.get_call_by_id = AsyncMock(return_value=created_call)
        mock_repo.count_applications_by_call = AsyncMock(return_value={})

        result = await service.create_call(data)
        assert result.id_call == 1
        mock_session.commit.assert_called_once()


@pytest.mark.anyio
async def test_create_call_activity_not_found(service):
    data = ApplicationCallCreate(activity_id="no-existe", degree_ids=None)
    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=None)
        with pytest.raises(HTTPException) as exc:
            await service.create_call(data)
        assert exc.value.status_code == 404


@pytest.mark.anyio
async def test_create_call_activity_already_has_call_integrity_error(
    service, mock_session, fake_activity
):
    data = ApplicationCallCreate(activity_id="act-001", degree_ids=None)
    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=fake_activity)
        mock_repo.get_degrees_by_ids = AsyncMock(return_value=[])
        mock_repo.create_call = AsyncMock(
            side_effect=IntegrityError("dup", {}, Exception())
        )
        with pytest.raises(HTTPException) as exc:
            await service.create_call(data)
        assert exc.value.status_code == 409
        mock_session.rollback.assert_called_once()


@pytest.mark.anyio
async def test_create_application_success(
    service, mock_session, firebase_user_student, fake_call_open, fake_staff_approved
):
    data = CallApplicationCreate(status="aceptada")
    created_app = MagicMock()
    created_app.id_application = 50
    app_full = MagicMock(spec=CallApplication)
    app_full.id_application = 50
    app_full.application_id_call = 1
    app_full.application_id_staff = 10
    app_full.application_status = ApplicationStatus.ACCEPTED
    app_full.application_responded_at = MagicMock()
    app_full.call = fake_call_open
    app_full.student_staff = fake_staff_approved

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=fake_call_open)
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_degree_ids_by_call = AsyncMock(return_value=[])
        mock_repo.get_application_by_call_and_staff = AsyncMock(return_value=None)
        mock_repo.create_application = AsyncMock(return_value=created_app)

        with patch.object(
            service, "_get_application_or_404", new_callable=AsyncMock
        ) as mock_get_app:
            mock_get_app.return_value = app_full
            result = await service.create_application(firebase_user_student, 1, data)
            assert result.id_application == 50
            mock_session.commit.assert_called_once()


@pytest.mark.anyio
async def test_create_application_call_closed(
    service, firebase_user_student, fake_call_closed, fake_staff_approved
):
    data = CallApplicationCreate(status="aceptada")
    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=fake_call_closed)
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        with pytest.raises(HTTPException) as exc:
            await service.create_application(firebase_user_student, 2, data)
        assert exc.value.status_code == 409


@pytest.mark.anyio
async def test_create_application_staff_not_approved(
    service, firebase_user_student, fake_call_open
):
    data = CallApplicationCreate(status="aceptada")
    staff_pending = MagicMock(spec=StudentStaff)
    staff_pending.staff_status = StaffStatus.PENDING
    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=fake_call_open)
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff_pending)
        with pytest.raises(HTTPException) as exc:
            await service.create_application(firebase_user_student, 1, data)
        assert exc.value.status_code == 403


@pytest.mark.anyio
async def test_create_application_out_of_population(
    service, firebase_user_student, fake_call_open, fake_staff_approved
):
    data = CallApplicationCreate(status="aceptada")
    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=fake_call_open)
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_degree_ids_by_call = AsyncMock(return_value=[99])
        with pytest.raises(HTTPException) as exc:
            await service.create_application(firebase_user_student, 1, data)
        assert exc.value.status_code == 403


@pytest.mark.anyio
async def test_create_application_duplicate_integrity_error(
    service, mock_session, firebase_user_student, fake_call_open, fake_staff_approved
):
    data = CallApplicationCreate(status="aceptada")
    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=fake_call_open)
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_degree_ids_by_call = AsyncMock(return_value=[])
        mock_repo.get_application_by_call_and_staff = AsyncMock(return_value=None)
        mock_repo.create_application = AsyncMock(
            side_effect=IntegrityError("dup", {}, Exception())
        )
        with pytest.raises(HTTPException) as exc:
            await service.create_application(firebase_user_student, 1, data)
        assert exc.value.status_code == 409
        mock_session.rollback.assert_called_once()


@pytest.mark.anyio
async def test_confirm_selection_empty_list_closes_call(
    service, mock_session, fake_call_open
):
    body = ConfirmSelectionRequest(selected_ids=[])
    closed_call = MagicMock(spec=ApplicationCall)
    closed_call.id_call = 1
    closed_call.call_id_activity = "act-001"
    closed_call.call_status = CallStatus.CLOSED
    closed_call.call_created_at = fake_call_open.call_created_at
    closed_call.degrees = []

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(side_effect=[fake_call_open, closed_call])
        mock_repo.list_applications_by_call = AsyncMock(return_value=[])
        mock_repo.update_call_status = AsyncMock()
        mock_repo.count_applications_by_call = AsyncMock(return_value={})
        result = await service.confirm_selection(1, body)
        assert result.call_status == CallStatus.CLOSED
        mock_session.commit.assert_called_once()
        mock_repo.create_activity_staff.assert_not_called()


@pytest.mark.anyio
async def test_confirm_selection_partial_creates_staff_and_waitlist(
    service, mock_session, fake_call_open
):
    body = ConfirmSelectionRequest(selected_ids=[100])
    closed_call = MagicMock(spec=ApplicationCall)
    closed_call.id_call = 1
    closed_call.call_id_activity = "act-001"
    closed_call.call_status = CallStatus.CLOSED
    closed_call.call_created_at = fake_call_open.call_created_at
    closed_call.degrees = []

    app_accepted1 = MagicMock(spec=CallApplication)
    app_accepted1.id_application = 100
    app_accepted1.application_status = ApplicationStatus.ACCEPTED
    app_accepted1.application_id_staff = 10
    app_accepted2 = MagicMock(spec=CallApplication)
    app_accepted2.id_application = 101
    app_accepted2.application_status = ApplicationStatus.ACCEPTED
    app_accepted2.application_id_staff = 11

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(side_effect=[fake_call_open, closed_call])
        mock_repo.list_applications_by_call = AsyncMock(
            return_value=[app_accepted1, app_accepted2]
        )
        mock_repo.update_application_status = AsyncMock()
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.update_call_status = AsyncMock()
        mock_repo.count_applications_by_call = AsyncMock(return_value={})
        result = await service.confirm_selection(1, body)
        assert result.call_status == CallStatus.CLOSED
        mock_repo.create_activity_staff.assert_called_once()
        assert mock_repo.update_application_status.call_count >= 2
        mock_session.commit.assert_called_once()
