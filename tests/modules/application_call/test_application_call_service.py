"""Pruebas unitarias para la lógica de negocio en ApplicationCallService y su repositorio.

Valida la creación de convocatorias, validaciones de postulaciones por perfil y carrera,
cierre y confirmación de selección de laborantes, listado de convocatorias disponibles
y trazabilidad de actividades asignadas.
"""

from datetime import UTC, datetime, time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.application_call.models.application_call_model import (
    ApplicationCall,
    CallStatus,
)
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
    CallApplication,
)
from app.modules.application_call.repositories import (
    application_call_repository,
)
from app.modules.application_call.schemas.application_call_schema import (
    ApplicationCallCreate,
    ApplicationStatusUpdate,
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
from app.modules.student_staff.schemas.schedule_schema import (
    AvailabilityRangesCheckResponse,
    OverlappingBlockInfo,
    StaffAvailabilityResult,
)


@pytest.fixture
def mock_session() -> AsyncMock:
    """Genera mock de sesión asíncrona de base de datos."""
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    return session


@pytest.fixture
def service(mock_session: AsyncMock) -> ApplicationCallService:
    """Instancia de ApplicationCallService con sesión simulada."""
    return ApplicationCallService(mock_session)


@pytest.fixture
def firebase_user_student() -> FirebaseUserSchema:
    """Usuario simulado con rol de estudiante laborante."""
    return FirebaseUserSchema(
        uid="student-uid",
        email="laborante@ufromail.cl",
        name="Estudiante Laborante",
    )


@pytest.fixture
def fake_activity() -> MagicMock:
    """Instancia simulada de Activity."""
    activity = MagicMock()
    activity.id_activity = "act-001"
    return activity


@pytest.fixture
def fake_call_open() -> MagicMock:
    """Instancia simulada de convocatoria abierta."""
    call = MagicMock(spec=ApplicationCall)
    call.id_call = 1
    call.call_id_activity = "act-001"
    call.call_status = CallStatus.OPEN
    call.call_created_at = MagicMock()
    call.degrees = []
    return call


@pytest.fixture
def fake_call_closed() -> MagicMock:
    """Instancia simulada de convocatoria cerrada."""
    call = MagicMock(spec=ApplicationCall)
    call.id_call = 2
    call.call_id_activity = "act-002"
    call.call_status = CallStatus.CLOSED
    call.call_created_at = MagicMock()
    call.degrees = []
    return call


@pytest.fixture
def fake_staff_approved() -> MagicMock:
    """Instancia simulada de laborante aprobado."""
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


@pytest.fixture
def fake_schedule_service() -> MagicMock:
    """Servicio de disponibilidad simulado con respuesta asíncrona configurable."""
    service = MagicMock()
    service.check_availability_for_ranges = AsyncMock()
    return service


@pytest.fixture
def fake_activity_lookup_service() -> MagicMock:
    """Servicio de consulta de actividades simulado con respuesta asíncrona."""
    service = MagicMock()
    service.get_activity_windows_by_ids = AsyncMock()
    return service


@pytest.fixture
def service_with_schedule(
    mock_session: AsyncMock,
    fake_schedule_service: MagicMock,
    fake_activity_lookup_service: MagicMock,
) -> ApplicationCallService:
    """Servicio de convocatorias con dependencias simuladas inyectadas."""
    return ApplicationCallService(
        mock_session,
        schedule_service=fake_schedule_service,
        activity_lookup_service=fake_activity_lookup_service,
    )


def _scheduled_activity(activity_id: str = "act-001") -> Activity:
    """Actividad con fechas válidas para construir ventanas de disponibilidad."""
    start = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)
    return Activity(
        id_activity=activity_id,
        activity_start_datetime=start,
        activity_end_datetime=datetime(2026, 11, 10, 11, 0, tzinfo=UTC),
        activity_type=ActivityType.FAIR,
        activity_status=ActivityStatus.SCHEDULED,
        activity_hourly_payment=5000,
        activity_id_coordinator=1,
    )


def _staff_result(
    staff_id: int = 10,
    *,
    is_busy: bool = False,
    has_schedule: bool = True,
    blocks: list[OverlappingBlockInfo] | None = None,
) -> StaffAvailabilityResult:
    """Resultado de disponibilidad de un laborante para una ventana."""
    return StaffAvailabilityResult(
        id_staff=staff_id,
        staff_name="Estudiante Laborante",
        staff_email="laborante@ufromail.cl",
        has_schedule=has_schedule,
        is_busy=is_busy,
        overlapping_blocks=blocks or [],
    )


def _overlapping_block() -> OverlappingBlockInfo:
    """Bloque de clase usado en los detalles de conflicto."""
    return OverlappingBlockInfo(
        block_subject_name="Cálculo I",
        block_subject_code="MAT101",
        block_weekday=2,
        block_start_time=time(9, 0),
        block_end_time=time(10, 30),
    )


def _ranges_response(
    results: dict[str, list[StaffAvailabilityResult]],
) -> AvailabilityRangesCheckResponse:
    """Respuesta simulada del motor de disponibilidad por rangos."""
    return AvailabilityRangesCheckResponse(year=2026, semester=2, results=results)


def _eligible_staff(staff_id: int, name: str, email: str) -> MagicMock:
    """Laborante elegible con usuario y carrera para el armado del DTO."""
    staff = MagicMock()
    staff.id_staff = staff_id
    staff.user = MagicMock(user_name=name, user_lastname="Laborante", user_email=email)
    staff.degree = MagicMock(degree_name="Ing. Civil Informática")
    staff.degree.faculty = None
    return staff


@pytest.mark.anyio
async def test_create_call_success(
    service: ApplicationCallService,
    mock_session: AsyncMock,
    fake_activity: MagicMock,
) -> None:
    """Valida la creación exitosa de una convocatoria abierta."""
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
async def test_create_call_activity_not_found(
    service: ApplicationCallService,
) -> None:
    """Valida que falle con 404 si la actividad vinculada no existe."""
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
    service: ApplicationCallService,
    mock_session: AsyncMock,
    fake_activity: MagicMock,
) -> None:
    """Valida conflicto 409 y rollback si la actividad ya posee una convocatoria."""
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
async def test_create_call_filters_busy_staff_and_recipients(
    mock_session: AsyncMock,
    fake_schedule_service: MagicMock,
) -> None:
    """Los laborantes ocupados salen de la nómina y de los correos."""
    notification = MagicMock()
    service = ApplicationCallService(
        mock_session,
        notification_service=notification,
        schedule_service=fake_schedule_service,
    )
    busy = _eligible_staff(11, "Ana", "ana@ufromail.cl")
    free = _eligible_staff(10, "Luis", "luis@ufromail.cl")
    created_call = MagicMock(spec=ApplicationCall)
    created_call.id_call = 1
    created_call.call_id_activity = "act-001"
    created_call.call_status = CallStatus.OPEN
    created_call.call_created_at = MagicMock()
    created_call.degrees = []
    fake_schedule_service.check_availability_for_ranges.return_value = _ranges_response(
        {
            "act-001": [
                _staff_result(11, is_busy=True),
                _staff_result(10, is_busy=False),
            ]
        }
    )

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=_scheduled_activity())
        mock_repo.get_degrees_by_ids = AsyncMock(return_value=[])
        mock_repo.get_eligible_staff_by_degree_ids = AsyncMock(
            return_value=[busy, free]
        )
        mock_repo.create_call = AsyncMock(return_value=created_call)
        mock_repo.create_call_degree = AsyncMock()
        mock_repo.get_call_by_id = AsyncMock(return_value=created_call)
        mock_repo.count_applications_by_call = AsyncMock(return_value={})

        result = await service.create_call(
            ApplicationCallCreate(activity_id="act-001", degree_ids=[])
        )

    assert [staff.id_staff for staff in result.eligible_staff] == [10]
    notification.notify_call_opened.assert_called_once()
    recipients = notification.notify_call_opened.call_args.args[0]
    assert [(recipient.name, recipient.email) for recipient in recipients] == [
        ("Luis Laborante", "luis@ufromail.cl")
    ]


@pytest.mark.anyio
async def test_create_call_keeps_staff_without_schedule(
    service_with_schedule: ApplicationCallService,
    fake_schedule_service: MagicMock,
) -> None:
    """Sin horario registrado el laborante sigue siendo elegible."""
    created_call = MagicMock(spec=ApplicationCall)
    created_call.id_call = 1
    created_call.call_id_activity = "act-001"
    created_call.call_status = CallStatus.OPEN
    created_call.call_created_at = MagicMock()
    created_call.degrees = []
    fake_schedule_service.check_availability_for_ranges.return_value = _ranges_response(
        {"act-001": [_staff_result(10, has_schedule=False, is_busy=False)]}
    )

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=_scheduled_activity())
        mock_repo.get_degrees_by_ids = AsyncMock(return_value=[])
        mock_repo.get_eligible_staff_by_degree_ids = AsyncMock(
            return_value=[_eligible_staff(10, "Ana", "ana@ufromail.cl")]
        )
        mock_repo.create_call = AsyncMock(return_value=created_call)
        mock_repo.create_call_degree = AsyncMock()
        mock_repo.get_call_by_id = AsyncMock(return_value=created_call)
        mock_repo.count_applications_by_call = AsyncMock(return_value={})

        result = await service_with_schedule.create_call(
            ApplicationCallCreate(activity_id="act-001", degree_ids=[])
        )

    assert [staff.id_staff for staff in result.eligible_staff] == [10]
    fake_schedule_service.check_availability_for_ranges.assert_awaited_once()


@pytest.mark.anyio
async def test_create_call_availability_failure_returns_503_without_commit(
    mock_session: AsyncMock,
    fake_schedule_service: MagicMock,
) -> None:
    """Un fallo del motor se traduce en 503 y no abre la convocatoria."""
    notification = MagicMock()
    service = ApplicationCallService(
        mock_session,
        notification_service=notification,
        schedule_service=fake_schedule_service,
    )
    fake_schedule_service.check_availability_for_ranges.side_effect = RuntimeError(
        "motor caído"
    )

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=_scheduled_activity())
        mock_repo.get_degrees_by_ids = AsyncMock(return_value=[])
        mock_repo.get_eligible_staff_by_degree_ids = AsyncMock(
            return_value=[_eligible_staff(10, "Ana", "ana@ufromail.cl")]
        )
        with pytest.raises(HTTPException) as exc:
            await service.create_call(
                ApplicationCallCreate(activity_id="act-001", degree_ids=[])
            )

        assert exc.value.status_code == 503
        mock_repo.create_call.assert_not_called()

    mock_session.commit.assert_not_called()
    mock_session.rollback.assert_not_called()
    notification.notify_call_opened.assert_not_called()


@pytest.mark.anyio
async def test_create_application_success(
    service: ApplicationCallService,
    mock_session: AsyncMock,
    firebase_user_student: FirebaseUserSchema,
    fake_call_open: MagicMock,
    fake_staff_approved: MagicMock,
) -> None:
    """Valida postulación exitosa de un laborante a una convocatoria abierta."""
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
    service: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
    fake_call_closed: MagicMock,
    fake_staff_approved: MagicMock,
) -> None:
    """Valida rechazo 409 al intentar postular a una convocatoria cerrada."""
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
    service: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
    fake_call_open: MagicMock,
) -> None:
    """Valida rechazo 403 al postular sin perfil de laborante aprobado."""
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
    service: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
    fake_call_open: MagicMock,
    fake_staff_approved: MagicMock,
) -> None:
    """Valida rechazo 403 cuando la carrera del laborante no está dentro de la convocatoria."""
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
    service: ApplicationCallService,
    mock_session: AsyncMock,
    firebase_user_student: FirebaseUserSchema,
    fake_call_open: MagicMock,
    fake_staff_approved: MagicMock,
) -> None:
    """Valida manejo de postulación duplicada con conflicto 409 y rollback."""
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
async def test_create_application_accept_conflict_returns_409(
    service_with_schedule: ApplicationCallService,
    mock_session: AsyncMock,
    firebase_user_student: FirebaseUserSchema,
    fake_call_open: MagicMock,
    fake_staff_approved: MagicMock,
    fake_schedule_service: MagicMock,
) -> None:
    """Una aceptación con choque se rechaza con 409 y no registra la postulación."""
    fake_schedule_service.check_availability_for_ranges.return_value = _ranges_response(
        {"act-001": [_staff_result(10, is_busy=True, blocks=[_overlapping_block()])]}
    )

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=fake_call_open)
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_degree_ids_by_call = AsyncMock(return_value=[])
        mock_repo.get_activity_by_id = AsyncMock(return_value=_scheduled_activity())

        with pytest.raises(HTTPException) as exc:
            await service_with_schedule.create_application(
                firebase_user_student, 1, CallApplicationCreate(status="aceptada")
            )

        assert exc.value.status_code == 409
        assert "MAT101" in exc.value.detail
        assert "09:00-10:30" in exc.value.detail
        mock_repo.get_application_by_call_and_staff.assert_not_called()
        mock_repo.create_application.assert_not_called()

    mock_session.commit.assert_not_called()


@pytest.mark.anyio
async def test_create_application_availability_failure_returns_503_without_commit(
    service_with_schedule: ApplicationCallService,
    mock_session: AsyncMock,
    firebase_user_student: FirebaseUserSchema,
    fake_call_open: MagicMock,
    fake_staff_approved: MagicMock,
    fake_schedule_service: MagicMock,
) -> None:
    """Un fallo del motor de horarios responde 503 sin crear la postulación."""
    fake_schedule_service.check_availability_for_ranges.side_effect = RuntimeError(
        "motor caído"
    )

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=fake_call_open)
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_degree_ids_by_call = AsyncMock(return_value=[])
        mock_repo.get_activity_by_id = AsyncMock(return_value=_scheduled_activity())

        with pytest.raises(HTTPException) as exc:
            await service_with_schedule.create_application(
                firebase_user_student, 1, CallApplicationCreate(status="aceptada")
            )

        assert exc.value.status_code == 503
        mock_repo.create_application.assert_not_called()

    mock_session.commit.assert_not_called()
    mock_session.rollback.assert_not_called()


@pytest.mark.anyio
async def test_create_application_rejected_status_skips_availability(
    service_with_schedule: ApplicationCallService,
    mock_session: AsyncMock,
    firebase_user_student: FirebaseUserSchema,
    fake_call_open: MagicMock,
    fake_staff_approved: MagicMock,
    fake_schedule_service: MagicMock,
) -> None:
    """Rechazar la convocatoria no consulta horarios ni bloquea por choque."""
    created_app = MagicMock()
    created_app.id_application = 51
    app_full = MagicMock(spec=CallApplication)
    app_full.id_application = 51
    app_full.application_id_call = 1
    app_full.application_id_staff = 10
    app_full.application_status = ApplicationStatus.REJECTED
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
            service_with_schedule, "_get_application_or_404", new_callable=AsyncMock
        ) as mock_get_app:
            mock_get_app.return_value = app_full
            result = await service_with_schedule.create_application(
                firebase_user_student, 1, CallApplicationCreate(status="rechazada")
            )

    assert result.id_application == 51
    mock_session.commit.assert_called_once()
    fake_schedule_service.check_availability_for_ranges.assert_not_awaited()
    mock_repo.get_activity_by_id.assert_not_called()


@pytest.mark.anyio
async def test_confirm_selection_empty_list_closes_call(
    service: ApplicationCallService,
    mock_session: AsyncMock,
    fake_call_open: MagicMock,
) -> None:
    """Valida que confirmar selección vacía cierre la convocatoria sin asignar personal."""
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
    service: ApplicationCallService,
    mock_session: AsyncMock,
    fake_call_open: MagicMock,
) -> None:
    """Valida asignación de seleccionados y cambio a lista de espera del resto."""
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
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=None
        )
        mock_repo.update_call_status = AsyncMock()
        mock_repo.count_applications_by_call = AsyncMock(return_value={})
        result = await service.confirm_selection(1, body)
        assert result.call_status == CallStatus.CLOSED
        mock_repo.create_activity_staff.assert_called_once()
        assert mock_repo.update_application_status.call_count >= 2
        mock_session.commit.assert_called_once()


@pytest.mark.anyio
@pytest.mark.parametrize("attended", [None, True])
async def test_confirm_selection_skips_existing_active_participation(
    service: ApplicationCallService,
    mock_session: AsyncMock,
    fake_call_open: MagicMock,
    attended: bool | None,
) -> None:
    """Valida que confirmar selección no duplique una participación activa."""
    body = ConfirmSelectionRequest(selected_ids=[100])
    closed_call = MagicMock(spec=ApplicationCall)
    closed_call.id_call = 1
    closed_call.call_id_activity = "act-001"
    closed_call.call_status = CallStatus.CLOSED
    closed_call.call_created_at = fake_call_open.call_created_at
    closed_call.degrees = []

    application = MagicMock(spec=CallApplication)
    application.id_application = 100
    application.application_status = ApplicationStatus.ACCEPTED
    application.application_id_staff = 10
    application.student_staff = MagicMock()

    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_attended = attended

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(side_effect=[fake_call_open, closed_call])
        mock_repo.list_applications_by_call = AsyncMock(return_value=[application])
        mock_repo.update_application_status = AsyncMock()
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.reactivate_activity_staff = AsyncMock()
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=participation
        )
        mock_repo.update_call_status = AsyncMock()
        mock_repo.count_applications_by_call = AsyncMock(return_value={})

        result = await service.confirm_selection(1, body)

    assert result.call_status == CallStatus.CLOSED
    mock_repo.create_activity_staff.assert_not_awaited()
    mock_repo.reactivate_activity_staff.assert_not_awaited()
    mock_repo.update_application_status.assert_awaited_once_with(
        mock_session, application, ApplicationStatus.SELECTED
    )
    mock_session.commit.assert_awaited_once()


@pytest.mark.anyio
async def test_confirm_selection_reactivates_attended_false(
    service: ApplicationCallService,
    mock_session: AsyncMock,
    fake_call_open: MagicMock,
) -> None:
    """Valida que confirmar selección reactive una participación no asistida."""
    body = ConfirmSelectionRequest(selected_ids=[100])
    closed_call = MagicMock(spec=ApplicationCall)
    closed_call.id_call = 1
    closed_call.call_id_activity = "act-001"
    closed_call.call_status = CallStatus.CLOSED
    closed_call.call_created_at = fake_call_open.call_created_at
    closed_call.degrees = []

    application = MagicMock(spec=CallApplication)
    application.id_application = 100
    application.application_status = ApplicationStatus.ACCEPTED
    application.application_id_staff = 10
    application.student_staff = MagicMock()

    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_attended = False

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(side_effect=[fake_call_open, closed_call])
        mock_repo.list_applications_by_call = AsyncMock(return_value=[application])
        mock_repo.update_application_status = AsyncMock()
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.reactivate_activity_staff = AsyncMock()
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=participation
        )
        mock_repo.update_call_status = AsyncMock()
        mock_repo.count_applications_by_call = AsyncMock(return_value={})

        result = await service.confirm_selection(1, body)

    assert result.call_status == CallStatus.CLOSED
    mock_repo.create_activity_staff.assert_not_awaited()
    mock_repo.reactivate_activity_staff.assert_awaited_once()
    mock_session.commit.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize("attended", [None, True])
async def test_update_application_status_skips_existing_active_participation(
    service: ApplicationCallService,
    mock_session: AsyncMock,
    attended: bool | None,
) -> None:
    """Valida que pasar a seleccionada no duplique una participación activa."""
    call = MagicMock(spec=ApplicationCall)
    call.id_call = 1
    call.call_id_activity = "act-001"
    call.call_status = CallStatus.CLOSED

    application = MagicMock(spec=CallApplication)
    application.id_application = 100
    application.application_id_call = 1
    application.application_id_staff = 10
    application.application_status = ApplicationStatus.WAITLISTED
    application.student_staff = MagicMock()

    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_attended = attended

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=call)
        mock_repo.get_application_by_id = AsyncMock(return_value=application)
        mock_repo.update_application_status = AsyncMock(return_value=application)
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.reactivate_activity_staff = AsyncMock()
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=participation
        )
        service._build_application_response = MagicMock()

        await service.update_application_status(
            1, 100, ApplicationStatusUpdate(status=ApplicationStatus.SELECTED)
        )

    mock_repo.create_activity_staff.assert_not_awaited()
    mock_repo.reactivate_activity_staff.assert_not_awaited()
    mock_session.commit.assert_awaited_once()


@pytest.mark.anyio
async def test_update_application_status_reactivates_attended_false(
    service: ApplicationCallService,
    mock_session: AsyncMock,
) -> None:
    """Valida que pasar a seleccionada reactive una participación no asistida."""
    call = MagicMock(spec=ApplicationCall)
    call.id_call = 1
    call.call_id_activity = "act-001"
    call.call_status = CallStatus.CLOSED

    application = MagicMock(spec=CallApplication)
    application.id_application = 100
    application.application_id_call = 1
    application.application_id_staff = 10
    application.application_status = ApplicationStatus.WAITLISTED
    application.student_staff = MagicMock()

    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_attended = False

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_call_by_id = AsyncMock(return_value=call)
        mock_repo.get_application_by_id = AsyncMock(return_value=application)
        mock_repo.update_application_status = AsyncMock(return_value=application)
        mock_repo.create_activity_staff = AsyncMock()
        mock_repo.reactivate_activity_staff = AsyncMock()
        mock_repo.get_activity_staff_by_activity_and_staff = AsyncMock(
            return_value=participation
        )
        service._build_application_response = MagicMock()

        await service.update_application_status(
            1, 100, ApplicationStatusUpdate(status=ApplicationStatus.SELECTED)
        )

    mock_repo.create_activity_staff.assert_not_awaited()
    mock_repo.reactivate_activity_staff.assert_awaited_once()
    mock_session.commit.assert_awaited_once()


def _fake_available_call(
    id_call: int, degree_ids: list[int] | None = None
) -> MagicMock:
    """Construye un mock de ApplicationCall con enlaces de carrera."""
    call = MagicMock(spec=ApplicationCall)
    call.id_call = id_call
    call.call_id_activity = f"act-{id_call:03d}"
    call.call_status = CallStatus.OPEN
    call.call_created_at = MagicMock()
    call.degrees = []
    for degree_id in degree_ids or []:
        link = MagicMock()
        link.call_degree_id_degree = degree_id
        call.degrees.append(link)
    return call


@pytest.mark.anyio
async def test_list_available_calls_returns_calls_for_staff_degree(
    service: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
    fake_staff_approved: MagicMock,
) -> None:
    """Valida filtrado de convocatorias disponibles según carrera del laborante."""
    with_restriction = _fake_available_call(1, [1])
    without_restriction = _fake_available_call(2, [])

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_available_calls = AsyncMock(
            return_value=[(with_restriction, None), (without_restriction, None)]
        )
        result = await service.list_available_calls(firebase_user_student)

        assert len(result) == 2
        assert result[0].id_call == 1
        assert result[0].activity_id == "act-001"
        assert result[0].degree_ids == [1]
        assert result[1].degree_ids == []
        assert result[1].my_status is None
        mock_repo.list_available_calls.assert_awaited_once_with(service.session, 10, 1)


@pytest.mark.anyio
async def test_list_available_calls_includes_my_status(
    service: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
    fake_staff_approved: MagicMock,
) -> None:
    """Valida mapeo del estado individual de postulación en la lista de convocatorias."""
    accepted = MagicMock(spec=CallApplication)
    accepted.application_status = ApplicationStatus.ACCEPTED
    rejected = MagicMock(spec=CallApplication)
    rejected.application_status = ApplicationStatus.REJECTED

    rows = [
        (_fake_available_call(1), accepted),
        (_fake_available_call(2), rejected),
        (_fake_available_call(3), None),
    ]

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_available_calls = AsyncMock(return_value=rows)
        result = await service.list_available_calls(firebase_user_student)

        assert [response.my_status for response in result] == [
            ApplicationStatus.ACCEPTED,
            ApplicationStatus.REJECTED,
            None,
        ]


@pytest.mark.anyio
async def test_list_available_calls_query_excludes_cancelled_and_finished() -> None:
    """Valida que la consulta SQL descarte actividades canceladas o finalizadas."""
    session = AsyncMock()
    query_result = MagicMock()
    query_result.all.return_value = []
    session.execute = AsyncMock(return_value=query_result)

    rows = await application_call_repository.list_available_calls(session, 10, 1)

    assert rows == []
    stmt = session.execute.await_args.args[0]
    sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "'abierta'" in sql
    assert "'cancelada'" in sql
    assert "'finalizada'" in sql
    assert "activity_start_datetime" in sql
    assert "application_call_degrees" in sql


@pytest.mark.anyio
async def test_list_available_calls_forbidden_without_approved_profile(
    service: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
) -> None:
    """Valida rechazo 403 al listar convocatorias sin contar con perfil aprobado."""
    pending = MagicMock(spec=StudentStaff)
    pending.staff_status = StaffStatus.PENDING

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=None)
        with pytest.raises(HTTPException) as exc:
            await service.list_available_calls(firebase_user_student)
        assert exc.value.status_code == 403

        mock_repo.get_staff_by_email = AsyncMock(return_value=pending)
        with pytest.raises(HTTPException) as exc:
            await service.list_available_calls(firebase_user_student)
        assert exc.value.status_code == 403

        mock_repo.list_available_calls.assert_not_called()


@pytest.mark.anyio
async def test_list_available_calls_hides_conflicting_calls(
    service_with_schedule: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
    fake_staff_approved: MagicMock,
    fake_schedule_service: MagicMock,
    fake_activity_lookup_service: MagicMock,
) -> None:
    """Las convocatorias con traslape no se muestran al laborante."""
    fake_schedule_service.check_availability_for_ranges.return_value = _ranges_response(
        {
            "act-001": [_staff_result(10, is_busy=False)],
            "act-002": [_staff_result(10, is_busy=True)],
        }
    )

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_available_calls = AsyncMock(
            return_value=[
                (_fake_available_call(1), None),
                (_fake_available_call(2), None),
            ]
        )
        fake_activity_lookup_service.get_activity_windows_by_ids.return_value = {
            "act-001": _scheduled_activity("act-001"),
            "act-002": _scheduled_activity("act-002"),
        }
        result = await service_with_schedule.list_available_calls(firebase_user_student)

    assert [call.id_call for call in result] == [1]
    payload = fake_schedule_service.check_availability_for_ranges.await_args.args[0]
    assert [item.range_id for item in payload.ranges] == ["act-001", "act-002"]


@pytest.mark.anyio
async def test_list_available_calls_uses_single_batch(
    service_with_schedule: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
    fake_staff_approved: MagicMock,
    fake_schedule_service: MagicMock,
    fake_activity_lookup_service: MagicMock,
) -> None:
    """Todas las convocatorias se verifican con una sola consulta de horarios."""
    fake_schedule_service.check_availability_for_ranges.return_value = _ranges_response(
        {f"act-{index:03d}": [_staff_result(10, is_busy=False)] for index in (1, 2, 3)}
    )

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_available_calls = AsyncMock(
            return_value=[(_fake_available_call(index), None) for index in (1, 2, 3)]
        )
        fake_activity_lookup_service.get_activity_windows_by_ids.return_value = {
            f"act-{index:03d}": _scheduled_activity(f"act-{index:03d}")
            for index in (1, 2, 3)
        }
        result = await service_with_schedule.list_available_calls(firebase_user_student)

    assert [call.id_call for call in result] == [1, 2, 3]
    fake_schedule_service.check_availability_for_ranges.assert_awaited_once()
    payload = fake_schedule_service.check_availability_for_ranges.await_args.args[0]
    assert len(payload.ranges) == 3
    fake_activity_lookup_service.get_activity_windows_by_ids.assert_awaited_once_with(
        ["act-001", "act-002", "act-003"]
    )


def _fake_participation(activity_id: str, attended: bool | None = None) -> MagicMock:
    """Construye un mock de ActivityStaff con fecha de asignación."""
    participation = MagicMock(spec=ActivityStaff)
    participation.act_staff_id_activity = activity_id
    participation.act_staff_assigned_at = datetime.now(UTC)
    participation.act_staff_attended = attended
    return participation


@pytest.mark.anyio
async def test_list_my_activities_maps_call_status_and_attendance(
    service: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
    fake_staff_approved: MagicMock,
) -> None:
    """Valida serialización correcta de asistencias y estados de convocatoria en actividades propias."""
    rows = [
        (_fake_participation("act-001"), CallStatus.OPEN),
        (_fake_participation("act-002", attended=True), CallStatus.CLOSED),
        (_fake_participation("act-003", attended=False), None),
    ]

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=fake_staff_approved)
        mock_repo.list_activity_staff_by_staff = AsyncMock(return_value=rows)
        result = await service.list_my_activities(firebase_user_student)

        assert [response.activity_id for response in result] == [
            "act-001",
            "act-002",
            "act-003",
        ]
        assert [response.call_status for response in result] == [
            CallStatus.OPEN,
            CallStatus.CLOSED,
            None,
        ]
        assert [response.attended for response in result] == [None, True, False]
        mock_repo.list_activity_staff_by_staff.assert_awaited_once_with(
            service.session, 10
        )


@pytest.mark.anyio
async def test_list_my_activities_forbidden_without_approved_profile(
    service: ApplicationCallService,
    firebase_user_student: FirebaseUserSchema,
) -> None:
    """Valida rechazo 403 al consultar actividades propias sin perfil aprobado."""
    pending = MagicMock(spec=StudentStaff)
    pending.staff_status = StaffStatus.PENDING

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_staff_by_email = AsyncMock(return_value=None)
        with pytest.raises(HTTPException) as exc:
            await service.list_my_activities(firebase_user_student)
        assert exc.value.status_code == 403

        mock_repo.get_staff_by_email = AsyncMock(return_value=pending)
        with pytest.raises(HTTPException) as exc:
            await service.list_my_activities(firebase_user_student)
        assert exc.value.status_code == 403

        mock_repo.list_activity_staff_by_staff.assert_not_called()


@pytest.mark.anyio
async def test_list_activity_staff_by_staff_joins_call_and_orders_desc() -> None:
    """Valida orden descendente y left join con convocatorias en la consulta del repositorio."""
    session = AsyncMock()
    participation = _fake_participation("act-001", attended=True)
    query_result = MagicMock()
    query_result.all.return_value = [(participation, CallStatus.OPEN)]
    session.execute = AsyncMock(return_value=query_result)

    rows = await application_call_repository.list_activity_staff_by_staff(session, 10)

    assert rows == [(participation, CallStatus.OPEN)]
    stmt = session.execute.await_args.args[0]
    sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "LEFT OUTER JOIN application_calls" in sql
    assert "application_calls.call_status" in sql
    assert "activity_staff.act_staff_id_staff" in sql
    assert "ORDER BY activity_staff.act_staff_assigned_at DESC" in sql


@pytest.mark.anyio
async def test_list_calls_uses_batched_count_query(
    service: ApplicationCallService,
    mock_session: AsyncMock,
) -> None:
    """Valida que list_calls obtenga todos los conteos con una sola consulta."""
    first_call = MagicMock(spec=ApplicationCall)
    first_call.id_call = 1
    first_call.call_id_activity = "act-001"
    first_call.call_status = CallStatus.OPEN
    first_call.call_created_at = datetime(2026, 3, 16, tzinfo=UTC)
    first_call.degrees = []

    second_call = MagicMock(spec=ApplicationCall)
    second_call.id_call = 2
    second_call.call_id_activity = "act-002"
    second_call.call_status = CallStatus.CLOSED
    second_call.call_created_at = datetime(2026, 3, 17, tzinfo=UTC)
    second_call.degrees = []

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.list_calls = AsyncMock(return_value=[first_call, second_call])
        mock_repo.count_applications_by_calls = AsyncMock(
            return_value={1: {"aceptada": 2}, 2: {"en_espera": 1}}
        )
        mock_repo.count_applications_by_call = AsyncMock(return_value={})

        result = await service.list_calls()

        mock_repo.list_calls.assert_awaited_once_with(mock_session)
        mock_repo.count_applications_by_calls.assert_awaited_once_with(
            mock_session, [1, 2]
        )
        mock_repo.count_applications_by_call.assert_not_awaited()

    assert [call.id_call for call in result] == [1, 2]
    assert result[0].counts.aceptada == 2
    assert result[0].counts.en_espera == 0
    assert result[1].counts.en_espera == 1
    assert result[1].counts.aceptada == 0


@pytest.mark.anyio
async def test_create_call_expands_faculty_ids_to_degree_ids(
    service: ApplicationCallService,
    mock_session: AsyncMock,
    fake_activity: MagicMock,
) -> None:
    """Valida que las facultades se expandan a carreras antes de guardar."""
    data = ApplicationCallCreate(activity_id="act-001", degree_ids=[9], faculty_ids=[3])

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=fake_activity)
        mock_repo.get_faculties_by_ids = AsyncMock(
            return_value=[MagicMock(id_faculty=3)]
        )
        mock_repo.get_degrees_by_ids = AsyncMock(return_value=[MagicMock(id_degree=9)])
        mock_repo.get_degrees_by_faculty_ids = AsyncMock(
            return_value=[MagicMock(id_degree=11), MagicMock(id_degree=12)]
        )
        mock_repo.get_eligible_staff_by_degree_ids = AsyncMock(return_value=[])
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

        await service.create_call(data)

        mock_repo.get_degrees_by_faculty_ids.assert_awaited_once_with(mock_session, [3])
        assert [
            call.args[2] for call in mock_repo.create_call_degree.await_args_list
        ] == [9, 11, 12]
        mock_session.commit.assert_called_once()


@pytest.mark.anyio
async def test_create_call_faculty_expansion_failure_returns_503(
    service: ApplicationCallService,
    mock_session: AsyncMock,
    fake_activity: MagicMock,
) -> None:
    """Valida que un fallo al expandir facultades impida abrir la convocatoria."""
    data = ApplicationCallCreate(activity_id="act-001", degree_ids=[], faculty_ids=[3])

    with patch(
        "app.modules.application_call.services.application_call_service.application_call_repository"
    ) as mock_repo:
        mock_repo.get_activity_by_id = AsyncMock(return_value=fake_activity)
        mock_repo.get_faculties_by_ids = AsyncMock(
            return_value=[MagicMock(id_faculty=3)]
        )
        mock_repo.get_degrees_by_faculty_ids = AsyncMock(
            side_effect=RuntimeError("db caída")
        )
        mock_repo.create_call = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await service.create_call(data)

        assert exc.value.status_code == 503
        assert exc.value.detail == (
            "No se pudieron resolver las carreras de las facultades indicadas."
        )
        mock_repo.create_call.assert_not_awaited()

    mock_session.commit.assert_not_called()
