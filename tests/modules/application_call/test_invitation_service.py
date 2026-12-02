"""Pruebas unitarias para la lógica de negocio de InvitationService.

Valida creación y reenvío de invitaciones, listado, respuestas del laborante
y la creación o reactivación de participaciones en activity_staff.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import ActivityStatus, ActivityType
from app.modules.application_call.models.activity_invitation_model import (
    ActivityInvitation,
    InvitationStatus,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.application_call.schemas.invitation_schema import (
    InvitationRespondRequest,
)
from app.modules.application_call.services.invitation_service import InvitationService
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.shared.notifications.schemas.notification_schema import (
    ActivityInvitationPayload,
    RecipientInfo,
    StaffAssignedPayload,
)
from app.shared.notifications.services.notification_service import (
    NotificationService,
)

REPO_PATH = (
    "app.modules.application_call.services.invitation_service."
    "application_call_repository"
)


@pytest.fixture
def mock_session() -> AsyncMock:
    """Genera mock de sesión asíncrona de base de datos."""
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()
    return session


@pytest.fixture
def service(mock_session: AsyncMock) -> InvitationService:
    """Instancia de InvitationService con sesión simulada."""
    return InvitationService(mock_session)


@pytest.fixture
def firebase_user() -> FirebaseUserSchema:
    """Usuario autenticado con correo de laborante."""
    return FirebaseUserSchema(
        uid="student-uid",
        email="laborante@ufromail.cl",
        name="Estudiante Laborante",
    )


def _activity(
    *,
    activity_id: str = "act-001",
    status: ActivityStatus = ActivityStatus.SCHEDULED,
    ends_in: timedelta = timedelta(hours=1),
) -> MagicMock:
    """Construye una actividad simulada con fechas y pago."""
    activity = MagicMock()
    activity.id_activity = activity_id
    activity.activity_type = ActivityType.TALK
    activity.activity_status = status
    activity.activity_start_datetime = datetime.now(UTC)
    activity.activity_end_datetime = datetime.now(UTC) + ends_in
    activity.activity_hourly_payment = 5000
    return activity


def _staff(
    *,
    staff_id: int = 10,
    status: StaffStatus = StaffStatus.APPROVED,
    email: str = "laborante@ufromail.cl",
) -> MagicMock:
    """Construye un laborante simulado con usuario y carrera."""
    staff = MagicMock(spec=StudentStaff)
    staff.id_staff = staff_id
    staff.staff_status = status
    staff.user = MagicMock()
    staff.user.user_name = "Estudiante"
    staff.user.user_lastname = "Laborante"
    staff.user.user_email = email
    staff.degree = MagicMock()
    staff.degree.degree_name = "Ing. Civil Informática"
    return staff


def _invitation(
    *,
    invitation_id: int = 1,
    status: InvitationStatus = InvitationStatus.PENDING,
    staff_id: int = 10,
    activity: MagicMock | None = None,
    staff: MagicMock | None = None,
) -> MagicMock:
    """Construye una invitación simulada con actividad y laborante."""
    invitation = MagicMock(spec=ActivityInvitation)
    invitation.id_invitation = invitation_id
    invitation.invitation_id_staff = staff_id
    invitation.invitation_status = status
    invitation.invitation_sent_at = datetime.now(UTC)
    invitation.invitation_responded_at = (
        None if status == InvitationStatus.PENDING else datetime.now(UTC)
    )
    invitation.activity = activity or _activity()
    invitation.student_staff = staff or _staff()
    return invitation


async def _update_response(
    session: AsyncMock,
    invitation: MagicMock,
    new_status: InvitationStatus,
    responded_at: datetime,
) -> MagicMock:
    """Simula la actualización de la respuesta de una invitación."""
    invitation.invitation_status = new_status
    invitation.invitation_responded_at = responded_at
    return invitation


@pytest.mark.anyio
async def test_create_invitations_new_pending(
    service: InvitationService,
    mock_session: AsyncMock,
) -> None:
    """Crea una invitación nueva y la deja pendiente."""
    activity = _activity()
    staff = _staff()
    invitation = _invitation()

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock(return_value=[staff])
        mock_repo.list_invitations_by_activity_and_staff_ids = AsyncMock(
            return_value=[]
        )
        mock_repo.list_activity_staff_by_activity_and_staff_ids = AsyncMock(
            return_value=[]
        )
        mock_repo.create_invitation = AsyncMock(return_value=invitation)
        mock_repo.reset_invitation_for_resend = AsyncMock()

        result = await service.create_invitations("act-001", [10])

    assert len(result) == 1
    assert result[0].status == InvitationStatus.PENDING
    assert result[0].activity.activity_hourly_payment == 5000
    mock_repo.create_invitation.assert_awaited_once_with(mock_session, "act-001", 10)
    mock_repo.reset_invitation_for_resend.assert_not_awaited()
    mock_session.commit.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "existing_status",
    [InvitationStatus.PENDING, InvitationStatus.REJECTED],
)
async def test_create_invitations_resends_existing(
    service: InvitationService,
    mock_session: AsyncMock,
    existing_status: InvitationStatus,
) -> None:
    """Reenvía una invitación pendiente o rechazada y la deja pendiente."""
    activity = _activity()
    staff = _staff()
    invitation = _invitation(status=existing_status)

    async def reset_invitation(
        session: AsyncMock, target: MagicMock, sent_at: datetime
    ) -> MagicMock:
        target.invitation_status = InvitationStatus.PENDING
        target.invitation_responded_at = None
        target.invitation_sent_at = sent_at
        return target

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock(return_value=[staff])
        mock_repo.list_invitations_by_activity_and_staff_ids = AsyncMock(
            return_value=[invitation]
        )
        mock_repo.list_activity_staff_by_activity_and_staff_ids = AsyncMock(
            return_value=[]
        )
        mock_repo.create_invitation = AsyncMock()
        mock_repo.reset_invitation_for_resend = AsyncMock(side_effect=reset_invitation)

        result = await service.create_invitations("act-001", [10])

    assert result[0].status == InvitationStatus.PENDING
    mock_repo.create_invitation.assert_not_awaited()
    mock_repo.reset_invitation_for_resend.assert_awaited_once()
    mock_session.commit.assert_awaited_once()


@pytest.mark.anyio
async def test_create_invitations_reinvite_accepted_conflict(
    service: InvitationService,
    mock_session: AsyncMock,
) -> None:
    """Rechaza reinvitar a un laborante que ya aceptó."""
    activity = _activity()
    staff = _staff()
    invitation = _invitation(status=InvitationStatus.ACCEPTED)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock(return_value=[staff])
        mock_repo.list_invitations_by_activity_and_staff_ids = AsyncMock(
            return_value=[invitation]
        )
        mock_repo.list_activity_staff_by_activity_and_staff_ids = AsyncMock(
            return_value=[]
        )
        mock_repo.create_invitation = AsyncMock()
        mock_repo.reset_invitation_for_resend = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 409
    mock_repo.create_invitation.assert_not_awaited()
    mock_repo.reset_invitation_for_resend.assert_not_awaited()
    mock_session.commit.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("attended", [None, True])
async def test_create_invitations_active_participation_conflict(
    service: InvitationService,
    mock_session: AsyncMock,
    attended: bool | None,
) -> None:
    """Rechaza invitar a un laborante que ya está asignado a la actividad."""
    activity = _activity()
    staff = _staff()
    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_id_staff = 10
    participation.act_staff_attended = attended

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock(return_value=[staff])
        mock_repo.list_invitations_by_activity_and_staff_ids = AsyncMock(
            return_value=[]
        )
        mock_repo.list_activity_staff_by_activity_and_staff_ids = AsyncMock(
            return_value=[participation]
        )
        mock_repo.create_invitation = AsyncMock()
        mock_repo.reset_invitation_for_resend = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 409
    mock_repo.create_invitation.assert_not_awaited()
    mock_repo.reset_invitation_for_resend.assert_not_awaited()
    mock_session.commit.assert_not_awaited()


@pytest.mark.anyio
async def test_create_invitations_attended_false_allows_invitation(
    service: InvitationService,
    mock_session: AsyncMock,
) -> None:
    """Permite invitar cuando la participación previa fue marcada como no asistida."""
    activity = _activity()
    staff = _staff()
    invitation = _invitation()
    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_id_staff = 10
    participation.act_staff_attended = False

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock(return_value=[staff])
        mock_repo.list_invitations_by_activity_and_staff_ids = AsyncMock(
            return_value=[]
        )
        mock_repo.list_activity_staff_by_activity_and_staff_ids = AsyncMock(
            return_value=[participation]
        )
        mock_repo.create_invitation = AsyncMock(return_value=invitation)
        mock_repo.reset_invitation_for_resend = AsyncMock()

        result = await service.create_invitations("act-001", [10])

    assert len(result) == 1
    mock_repo.create_invitation.assert_awaited_once_with(mock_session, "act-001", 10)
    mock_session.commit.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "activity_status, ends_in",
    [
        (ActivityStatus.CANCELLED, timedelta(hours=1)),
        (ActivityStatus.FINISHED, timedelta(hours=1)),
        (ActivityStatus.SCHEDULED, timedelta(hours=-1)),
    ],
)
async def test_create_invitations_activity_unavailable(
    service: InvitationService,
    activity_status: ActivityStatus,
    ends_in: timedelta,
) -> None:
    """Rechaza invitar en actividades canceladas, finalizadas o terminadas."""
    activity = _activity(status=activity_status, ends_in=ends_in)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 409
    mock_repo.get_staff_by_ids.assert_not_awaited()


@pytest.mark.anyio
async def test_create_invitations_unknown_staff(
    service: InvitationService,
) -> None:
    """Rechaza invitar a un laborante inexistente."""
    activity = _activity()

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock(return_value=[])

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [99])

    assert exc.value.status_code == 404


@pytest.mark.anyio
async def test_create_invitations_unapproved_staff(
    service: InvitationService,
) -> None:
    """Rechaza invitar a un laborante no aprobado."""
    activity = _activity()
    staff = _staff(status=StaffStatus.PENDING)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock(return_value=[staff])

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 403


@pytest.mark.anyio
async def test_create_invitations_empty_staff_ids(
    service: InvitationService,
) -> None:
    """Rechaza una creación sin laborantes."""
    with pytest.raises(HTTPException) as exc:
        await service.create_invitations("act-001", [])

    assert exc.value.status_code == 400


@pytest.mark.anyio
async def test_create_invitations_integrity_error(
    service: InvitationService,
    mock_session: AsyncMock,
) -> None:
    """Hace rollback y responde 409 ante una carrera de unicidad."""
    activity = _activity()
    staff = _staff()

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.get_staff_by_ids = AsyncMock(return_value=[staff])
        mock_repo.list_invitations_by_activity_and_staff_ids = AsyncMock(
            return_value=[]
        )
        mock_repo.list_activity_staff_by_activity_and_staff_ids = AsyncMock(
            return_value=[]
        )
        mock_repo.create_invitation = AsyncMock(
            side_effect=IntegrityError("dup", {}, Exception())
        )

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 409
    mock_session.rollback.assert_awaited_once()


@pytest.mark.anyio
async def test_list_my_invitations(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Lista las invitaciones del laborante autenticado."""
    staff = _staff()
    invitation = _invitation(staff=staff)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.list_invitations_by_staff = AsyncMock(return_value=[invitation])

        result = await service.list_my_invitations(firebase_user)

    assert len(result) == 1
    assert result[0].staff_email == "laborante@ufromail.cl"
    mock_repo.list_invitations_by_staff.assert_awaited_once_with(service.session, 10)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "staff",
    [None, _staff(status=StaffStatus.PENDING)],
)
async def test_list_my_invitations_forbidden(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
    staff: MagicMock | None,
) -> None:
    """Rechaza listar invitaciones sin perfil aprobado."""
    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.list_invitations_by_staff = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.list_my_invitations(firebase_user)

    assert exc.value.status_code == 403
    mock_repo.list_invitations_by_staff.assert_not_awaited()


@pytest.mark.anyio
async def test_list_activity_invitations(
    service: InvitationService,
) -> None:
    """Lista las invitaciones asociadas a una actividad."""
    activity = _activity()
    invitation = _invitation(activity=activity)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
        mock_repo.list_invitations_by_activity = AsyncMock(return_value=[invitation])

        result = await service.list_activity_invitations("act-001")

    assert len(result) == 1
    assert result[0].activity_id == "act-001"


@pytest.mark.anyio
async def test_list_activity_invitations_not_found(
    service: InvitationService,
) -> None:
    """Rechaza listar invitaciones de una actividad inexistente."""
    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=None)
        mock_repo.list_invitations_by_activity = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.list_activity_invitations("act-404")

    assert exc.value.status_code == 404
    mock_repo.list_invitations_by_activity.assert_not_awaited()


@pytest.mark.anyio
async def test_respond_accept_creates_activity_staff(
    service: InvitationService,
    mock_session: AsyncMock,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Aceptar una invitación crea la participación del laborante."""
    staff = _staff()
    activity = _activity()
    invitation = _invitation(activity=activity, staff=staff)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=None
        )
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.reactivate_activity_staff = AsyncMock()
        mock_repo.update_invitation_response = AsyncMock(side_effect=_update_response)

        result = await service.respond_to_invitation(
            1,
            firebase_user,
            InvitationRespondRequest(status="aceptada"),
        )

    assert result.status == InvitationStatus.ACCEPTED
    mock_repo.create_activity_staff.assert_awaited_once_with(
        mock_session, "act-001", 10
    )
    mock_repo.reactivate_activity_staff.assert_not_awaited()
    mock_session.commit.assert_awaited_once()


@pytest.mark.anyio
async def test_respond_accept_reactivates_attended_false(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Aceptar una invitación reactiva una participación marcada como no asistida."""
    staff = _staff()
    activity = _activity()
    invitation = _invitation(activity=activity, staff=staff)
    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_attended = False

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=participation
        )
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.reactivate_activity_staff = AsyncMock()
        mock_repo.update_invitation_response = AsyncMock(side_effect=_update_response)

        await service.respond_to_invitation(
            1,
            firebase_user,
            InvitationRespondRequest(status="aceptada"),
        )

    mock_repo.create_activity_staff.assert_not_awaited()
    mock_repo.reactivate_activity_staff.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize("attended", [None, True])
async def test_respond_accept_existing_active_does_not_duplicate(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
    attended: bool | None,
) -> None:
    """Aceptar una invitación no duplica una participación ya activa."""
    staff = _staff()
    activity = _activity()
    invitation = _invitation(activity=activity, staff=staff)
    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_attended = attended

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=participation
        )
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.reactivate_activity_staff = AsyncMock()
        mock_repo.update_invitation_response = AsyncMock(side_effect=_update_response)

        await service.respond_to_invitation(
            1,
            firebase_user,
            InvitationRespondRequest(status="aceptada"),
        )

    mock_repo.create_activity_staff.assert_not_awaited()
    mock_repo.reactivate_activity_staff.assert_not_awaited()


@pytest.mark.anyio
async def test_respond_reject_does_not_touch_activity_staff(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Rechazar una invitación no crea ni reactiva participaciones."""
    staff = _staff()
    activity = _activity()
    invitation = _invitation(activity=activity, staff=staff)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock()
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.reactivate_activity_staff = AsyncMock()
        mock_repo.update_invitation_response = AsyncMock(side_effect=_update_response)

        result = await service.respond_to_invitation(
            1,
            firebase_user,
            InvitationRespondRequest(status="rechazada"),
        )

    assert result.status == InvitationStatus.REJECTED
    mock_repo.get_activity_staff_by_activity_and_staff.assert_not_awaited()
    mock_repo.create_activity_staff.assert_not_awaited()
    mock_repo.reactivate_activity_staff.assert_not_awaited()


@pytest.mark.anyio
async def test_respond_invitation_from_other_staff_forbidden(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Rechaza responder una invitación de otro laborante."""
    staff = _staff()
    invitation = _invitation(staff_id=99)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.update_invitation_response = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.respond_to_invitation(
                1,
                firebase_user,
                InvitationRespondRequest(status="aceptada"),
            )

    assert exc.value.status_code == 403
    mock_repo.update_invitation_response.assert_not_awaited()


@pytest.mark.anyio
async def test_respond_already_answered_conflict(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Rechaza responder una invitación que ya fue respondida."""
    staff = _staff()
    invitation = _invitation(status=InvitationStatus.ACCEPTED, staff=staff)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.update_invitation_response = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.respond_to_invitation(
                1,
                firebase_user,
                InvitationRespondRequest(status="rechazada"),
            )

    assert exc.value.status_code == 409
    mock_repo.update_invitation_response.assert_not_awaited()


@pytest.mark.anyio
async def test_respond_invitation_not_found(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Rechaza responder una invitación inexistente."""
    staff = _staff()

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=None)

        with pytest.raises(HTTPException) as exc:
            await service.respond_to_invitation(
                1,
                firebase_user,
                InvitationRespondRequest(status="aceptada"),
            )

    assert exc.value.status_code == 404


@pytest.mark.anyio
@pytest.mark.parametrize(
    "activity_status, ends_in",
    [
        (ActivityStatus.CANCELLED, timedelta(hours=1)),
        (ActivityStatus.FINISHED, timedelta(hours=1)),
        (ActivityStatus.SCHEDULED, timedelta(hours=-1)),
    ],
)
async def test_respond_activity_unavailable(
    service: InvitationService,
    firebase_user: FirebaseUserSchema,
    activity_status: ActivityStatus,
    ends_in: timedelta,
) -> None:
    """Rechaza responder una invitación de una actividad no disponible."""
    staff = _staff()
    activity = _activity(status=activity_status, ends_in=ends_in)
    invitation = _invitation(activity=activity, staff=staff)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock()
        mock_repo.update_invitation_response = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.respond_to_invitation(
                1,
                firebase_user,
                InvitationRespondRequest(status="aceptada"),
            )

    assert exc.value.status_code == 409
    mock_repo.get_activity_staff_by_activity_and_staff.assert_not_awaited()
    mock_repo.update_invitation_response.assert_not_awaited()


@pytest.mark.anyio
async def test_respond_integrity_error(
    service: InvitationService,
    mock_session: AsyncMock,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Hace rollback y responde 409 ante una carrera de unicidad."""
    staff = _staff()
    activity = _activity()
    invitation = _invitation(activity=activity, staff=staff)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=None
        )
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.update_invitation_response = AsyncMock(
            side_effect=IntegrityError("dup", {}, Exception())
        )

        with pytest.raises(HTTPException) as exc:
            await service.respond_to_invitation(
                1,
                firebase_user,
                InvitationRespondRequest(status="aceptada"),
            )

    assert exc.value.status_code == 409
    mock_session.rollback.assert_awaited_once()


@pytest.mark.anyio
async def test_respond_accept_notifies_staff_assigned(
    mock_session: AsyncMock,
    firebase_user: FirebaseUserSchema,
) -> None:
    """Aceptar una invitación con notification_service inyectado encola el correo con StaffAssignedPayload."""
    mock_notification = MagicMock(spec=NotificationService)
    service = InvitationService(mock_session, notification_service=mock_notification)
    staff = _staff()
    activity = _activity()
    invitation = _invitation(activity=activity, staff=staff)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=None
        )
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.update_invitation_response = AsyncMock(side_effect=_update_response)
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)

        result = await service.respond_to_invitation(
            1,
            firebase_user,
            InvitationRespondRequest(status="aceptada"),
        )

    assert result.status == InvitationStatus.ACCEPTED
    mock_notification.notify_staff_assigned.assert_called_once()
    recipients, payload = mock_notification.notify_staff_assigned.call_args.args
    assert recipients == [
        RecipientInfo(name="Estudiante Laborante", email="laborante@ufromail.cl")
    ]
    assert isinstance(payload, StaffAssignedPayload)
    assert payload.via_call is False
    assert payload.activity.activity_id == "act-001"


def _activity_with_coordinator() -> MagicMock:
    """Actividad simulada cuyo coordinador tiene datos reales (para Reply-To)."""
    activity = _activity()
    activity.coordinator.user.user_name = "Carlos"
    activity.coordinator.user.user_lastname = "Soto"
    activity.coordinator.user.user_email = "carlos@ufrontera.cl"
    return activity


def _calendar(summary: str = "Charla de bienvenida") -> MagicMock:
    """Calendar simulado que devuelve un evento con título, descripción y lugar."""
    calendar = MagicMock()
    calendar.get_event.return_value = MagicMock(
        summary=summary, description="Detalle", location="Sala 1"
    )
    return calendar


def _notifying_service(
    mock_session: AsyncMock, calendar: MagicMock | None = None
) -> tuple[InvitationService, MagicMock, MagicMock]:
    """Servicio con Calendar y notificaciones simuladas."""
    notification = MagicMock(spec=NotificationService)
    calendar = calendar or _calendar()
    return (
        InvitationService(
            mock_session, calendar_service=calendar, notification_service=notification
        ),
        notification,
        calendar,
    )


def _patch_create_flow(
    mock_repo: MagicMock,
    activity: MagicMock,
    staff_list: list[MagicMock],
    existing: list[MagicMock] | None = None,
) -> None:
    """Configura el repositorio simulado para el flujo de creación de invitaciones."""
    mock_repo.get_activity_by_id = AsyncMock(return_value=activity)
    mock_repo.get_staff_by_ids = AsyncMock(return_value=staff_list)
    mock_repo.list_invitations_by_activity_and_staff_ids = AsyncMock(
        return_value=existing or []
    )
    mock_repo.list_activity_staff_by_activity_and_staff_ids = AsyncMock(return_value=[])
    mock_repo.create_invitation = AsyncMock(
        side_effect=lambda session, activity_id, staff_id: _invitation(
            staff_id=staff_id
        )
    )

    async def reset_invitation(
        session: AsyncMock, target: MagicMock, sent_at: datetime
    ) -> MagicMock:
        target.invitation_status = InvitationStatus.PENDING
        target.invitation_responded_at = None
        target.invitation_sent_at = sent_at
        return target

    mock_repo.reset_invitation_for_resend = AsyncMock(side_effect=reset_invitation)


@pytest.mark.anyio
async def test_create_invitations_notifies_new_invitation(
    mock_session: AsyncMock,
) -> None:
    """Una invitación nueva encola el correo con título de Calendar y coordinador."""
    service, notification, calendar = _notifying_service(mock_session)

    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(mock_repo, _activity_with_coordinator(), [_staff()])

        result = await service.create_invitations("act-001", [10])

    assert len(result) == 1
    notification.notify_activity_invitation.assert_called_once()
    recipients, payload = notification.notify_activity_invitation.call_args.args
    assert recipients == [
        RecipientInfo(name="Estudiante Laborante", email="laborante@ufromail.cl")
    ]
    assert isinstance(payload, ActivityInvitationPayload)
    assert payload.activity.title == "Charla de bienvenida"
    assert payload.activity.activity_id == "act-001"
    assert payload.activity.coordinator_name == "Carlos Soto"
    assert payload.activity.coordinator_email == "carlos@ufrontera.cl"
    calendar.get_event.assert_called_once_with("act-001")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "existing_status",
    [InvitationStatus.PENDING, InvitationStatus.REJECTED],
)
async def test_create_invitations_notifies_resend(
    mock_session: AsyncMock,
    existing_status: InvitationStatus,
) -> None:
    """Reenviar una invitación pendiente o rechazada también notifica."""
    service, notification, _ = _notifying_service(mock_session)
    existing = _invitation(status=existing_status)

    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(
            mock_repo, _activity_with_coordinator(), [_staff()], [existing]
        )

        await service.create_invitations("act-001", [10])

    mock_repo.create_invitation.assert_not_awaited()
    notification.notify_activity_invitation.assert_called_once()
    recipients, _ = notification.notify_activity_invitation.call_args.args
    assert [r.email for r in recipients] == ["laborante@ufromail.cl"]


@pytest.mark.anyio
async def test_create_invitations_two_staff_single_notification(
    mock_session: AsyncMock,
) -> None:
    """Dos laborantes en una solicitud generan una notificación y una lectura de Calendar."""
    service, notification, calendar = _notifying_service(mock_session)
    staff_a = _staff(staff_id=10, email="a@ufromail.cl")
    staff_b = _staff(staff_id=11, email="b@ufromail.cl")

    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(mock_repo, _activity_with_coordinator(), [staff_a, staff_b])

        await service.create_invitations("act-001", [10, 11])

    notification.notify_activity_invitation.assert_called_once()
    recipients, _ = notification.notify_activity_invitation.call_args.args
    assert [r.email for r in recipients] == ["a@ufromail.cl", "b@ufromail.cl"]
    calendar.get_event.assert_called_once()


@pytest.mark.anyio
async def test_create_invitations_activity_not_found_does_not_notify(
    mock_session: AsyncMock,
) -> None:
    """Una actividad inexistente (404) no notifica."""
    service, notification, _ = _notifying_service(mock_session)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=None)

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 404
    notification.notify_activity_invitation.assert_not_called()


@pytest.mark.anyio
async def test_create_invitations_unapproved_staff_does_not_notify(
    mock_session: AsyncMock,
) -> None:
    """Un laborante no aprobado (403) no genera notificación."""
    service, notification, _ = _notifying_service(mock_session)

    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(
            mock_repo,
            _activity_with_coordinator(),
            [_staff(status=StaffStatus.PENDING)],
        )

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 403
    notification.notify_activity_invitation.assert_not_called()


@pytest.mark.anyio
async def test_create_invitations_already_accepted_does_not_notify(
    mock_session: AsyncMock,
) -> None:
    """Reinvitar a quien ya aceptó (409) no genera notificación."""
    service, notification, _ = _notifying_service(mock_session)
    accepted = _invitation(status=InvitationStatus.ACCEPTED)

    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(
            mock_repo, _activity_with_coordinator(), [_staff()], [accepted]
        )

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 409
    notification.notify_activity_invitation.assert_not_called()


@pytest.mark.anyio
async def test_create_invitations_integrity_error_does_not_notify(
    mock_session: AsyncMock,
) -> None:
    """Un IntegrityError en el commit (409) no genera notificación."""
    service, notification, _ = _notifying_service(mock_session)
    mock_session.commit.side_effect = IntegrityError("x", {}, Exception())

    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(mock_repo, _activity_with_coordinator(), [_staff()])

        with pytest.raises(HTTPException) as exc:
            await service.create_invitations("act-001", [10])

    assert exc.value.status_code == 409
    mock_session.rollback.assert_awaited_once()
    notification.notify_activity_invitation.assert_not_called()


@pytest.mark.anyio
async def test_create_invitations_calendar_failure_uses_fallback_title(
    mock_session: AsyncMock,
) -> None:
    """Si Calendar falla se notifica igual con el título genérico."""
    calendar = MagicMock()
    calendar.get_event.side_effect = RuntimeError("calendar caído")
    service, notification, _ = _notifying_service(mock_session, calendar)

    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(mock_repo, _activity_with_coordinator(), [_staff()])

        result = await service.create_invitations("act-001", [10])

    assert len(result) == 1
    _, payload = notification.notify_activity_invitation.call_args.args
    assert payload.activity.title == f"Actividad ({ActivityType.TALK.value})"


@pytest.mark.anyio
async def test_create_invitations_notification_failure_does_not_break(
    mock_session: AsyncMock,
) -> None:
    """Un fallo al encolar el correo no rompe la invitación ya confirmada."""
    service, notification, _ = _notifying_service(mock_session)
    notification.notify_activity_invitation.side_effect = RuntimeError("boom")

    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(mock_repo, _activity_with_coordinator(), [_staff()])

        result = await service.create_invitations("act-001", [10])

    assert len(result) == 1
    mock_session.commit.assert_awaited_once()
    notification.notify_activity_invitation.assert_called_once()


@pytest.mark.anyio
async def test_create_invitations_without_notification_service_unchanged(
    service: InvitationService,
    mock_session: AsyncMock,
) -> None:
    """Sin notification_service el comportamiento no cambia."""
    with patch(REPO_PATH) as mock_repo:
        _patch_create_flow(mock_repo, _activity_with_coordinator(), [_staff()])

        result = await service.create_invitations("act-001", [10])

    assert len(result) == 1
    mock_session.commit.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize("answer", ["aceptada", "rechazada"])
async def test_respond_never_sends_invitation_email(
    mock_session: AsyncMock,
    firebase_user: FirebaseUserSchema,
    answer: str,
) -> None:
    """Responder una invitación nunca envía el correo de invitación."""
    service, notification, _ = _notifying_service(mock_session)
    staff = _staff()
    activity = _activity_with_coordinator()
    invitation = _invitation(activity=activity, staff=staff)

    with patch(REPO_PATH) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=staff)
        mock_repo.get_invitation_by_id = AsyncMock(return_value=invitation)
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=None
        )
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.update_invitation_response = AsyncMock(side_effect=_update_response)
        mock_repo.get_activity_by_id = AsyncMock(return_value=activity)

        await service.respond_to_invitation(
            1, firebase_user, InvitationRespondRequest(status=answer)
        )

    notification.notify_activity_invitation.assert_not_called()
