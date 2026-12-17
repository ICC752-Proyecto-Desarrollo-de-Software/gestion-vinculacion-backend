"""Pruebas unitarias para la lógica de negocio en ActivityService.

Valida la orquestación híbrida de creación de actividades registrando primero en
Google Calendar y luego persistiendo la actividad en la base de datos PostgreSQL.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, status

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import (
    Activity,
    ActivityStatus,
    ActivityType,
)
from app.modules.activities.schemas.activity_schema import (
    ActivityCreate,
    ActivityUpdate,
)
from app.modules.activities.services.activity_service import ActivityService
from app.shared.calendar.schemas.calendar_schema import (
    CalendarEventListResponse,
    CalendarEventResponse,
)
from app.shared.calendar.services.calendar_service import CalendarEventNotFoundError


@pytest.fixture
def mock_coordinator_user() -> FirebaseUserSchema:
    """Genera usuario simulado con rol de coordinador."""
    return FirebaseUserSchema(
        uid="coord-uid-123",
        email="coordinador@ufrontera.cl",
        role="coordinador",
    )


@pytest.fixture
def sample_activity_create_payload() -> ActivityCreate:
    """Genera datos de prueba válidos para crear una actividad."""
    now = datetime.now(UTC)
    return ActivityCreate(
        title="Taller Vocacional Liceo Pablo Neruda",
        description="Charla y talleres prácticos de ingeniería.",
        location="Temuco, Calle Balmaceda 123",
        start_datetime=now + timedelta(days=2),
        end_datetime=now + timedelta(days=2, hours=3),
        activity_type=ActivityType.VOCATIONAL_WORKSHOP,
        activity_hourly_payment=30000,
        attendees=["laborante@ufromail.cl"],
    )


@pytest.mark.anyio
async def test_activity_service_create_activity_success(
    mock_coordinator_user: FirebaseUserSchema,
    sample_activity_create_payload: ActivityCreate,
) -> None:
    """Valida que create_activity registre primero en Calendar y luego persista en PostgreSQL."""
    mock_db = AsyncMock()
    mock_calendar_service = MagicMock()

    # Mock del evento creado en Calendar
    mock_calendar_service.create_event.return_value = CalendarEventResponse(
        id="cal-evt-999",
        summary=sample_activity_create_payload.title,
        description=sample_activity_create_payload.description,
        location=sample_activity_create_payload.location,
        start_time=sample_activity_create_payload.start_datetime,
        end_time=sample_activity_create_payload.end_datetime,
        attendees=["laborante@ufromail.cl"],
        html_link="https://calendar.google.com/test",
    )

    service = ActivityService(mock_db, mock_calendar_service)

    # Mock de resolución de coordinador y repositorio
    with (
        patch(
            "app.modules.activities.services.activity_service._resolve_coordinator_id",
            return_value=1,
        ),
        patch.object(
            service.repository,
            "create",
            side_effect=lambda act: act,
        ),
        patch.object(
            service.repository,
            "get_by_id",
            return_value=Activity(
                id_activity="cal-evt-999",
                activity_start_datetime=sample_activity_create_payload.start_datetime,
                activity_end_datetime=sample_activity_create_payload.end_datetime,
                activity_type=sample_activity_create_payload.activity_type,
                activity_status=ActivityStatus.SCHEDULED,
                activity_hourly_payment=30000,
                activity_id_coordinator=1,
            ),
        ),
    ):
        response = await service.create_activity(
            sample_activity_create_payload,
            mock_coordinator_user,
        )

    assert response.id_activity == "cal-evt-999"
    assert response.title == sample_activity_create_payload.title
    assert response.activity_hourly_payment == 30000
    assert response.id_coordinator == 1
    mock_calendar_service.create_event.assert_called_once()


def _make_dummy_activity(
    act_id: str, status: ActivityStatus = ActivityStatus.SCHEDULED
) -> Activity:
    now = datetime.now(UTC)
    return Activity(
        id_activity=act_id,
        activity_start_datetime=now + timedelta(days=1),
        activity_end_datetime=now + timedelta(days=1, hours=2),
        activity_type=ActivityType.VOCATIONAL_WORKSHOP,
        activity_status=status,
        activity_hourly_payment=25000,
        activity_id_coordinator=1,
    )


def _make_calendar_cancelled_response(act_id: str) -> CalendarEventListResponse:
    now = datetime.now(UTC)
    return CalendarEventListResponse(
        items=[
            CalendarEventResponse(
                id=act_id,
                summary="Taller Cancelado en Calendar",
                description="Descripción preservada en papelera",
                location="Sala 101",
                start_time=now + timedelta(days=1),
                end_time=now + timedelta(days=1, hours=2),
                status="cancelled",
            )
        ],
        total_count=1,
    )


@pytest.mark.anyio
async def test_activity_service_list_activities_syncs_cancelled_and_excludes_by_default() -> (
    None
):
    """Valida que list_activities sincronice en BD eventos cancelados y los excluya si no se piden canceladas."""
    mock_db = AsyncMock()
    mock_cal = MagicMock()
    act = _make_dummy_activity("evt-canc-1")
    mock_cal.list_events.return_value = _make_calendar_cancelled_response("evt-canc-1")
    service = ActivityService(mock_db, mock_cal)

    with (
        patch.object(service.repository, "list_activities", return_value=[act]),
        patch.object(
            service.repository,
            "update_activities_status_batch",
            new_callable=AsyncMock,
        ) as mock_batch,
    ):
        result_default = await service.list_activities()
        mock_batch.assert_awaited_once_with(["evt-canc-1"], ActivityStatus.CANCELLED)
        assert result_default.total_count == 0

        # Si el cliente solicita explícitamente canceladas, se retorna con su metadata
        result_cancelled = await service.list_activities(
            activity_status=ActivityStatus.CANCELLED
        )
        assert result_cancelled.total_count == 1
        assert result_cancelled.items[0].activity_status == ActivityStatus.CANCELLED
        assert result_cancelled.items[0].title == "Taller Cancelado en Calendar"


@pytest.mark.anyio
async def test_activity_service_get_activity_transitions_to_cancelled_on_cancelled_event() -> (
    None
):
    """Valida que get_activity transicione a CANCELLED si el evento en Calendar tiene status cancelled."""
    mock_db = AsyncMock()
    mock_calendar_service = MagicMock()
    now = datetime.now(UTC)

    act_scheduled = Activity(
        id_activity="evt-canc-2",
        activity_start_datetime=now + timedelta(days=2),
        activity_end_datetime=now + timedelta(days=2, hours=2),
        activity_type=ActivityType.FAIR,
        activity_status=ActivityStatus.SCHEDULED,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )

    mock_calendar_service.get_event.return_value = CalendarEventResponse(
        id="evt-canc-2",
        summary="Feria Cancelada",
        description="Feria vocacional",
        location="Gimnasio",
        start_time=now + timedelta(days=2),
        end_time=now + timedelta(days=2, hours=2),
        status="cancelled",
    )

    service = ActivityService(mock_db, mock_calendar_service)

    async def fake_update_status(act: Activity, new_status: ActivityStatus) -> Activity:
        act.activity_status = new_status
        return act

    with (
        patch.object(service.repository, "get_by_id", return_value=act_scheduled),
        patch.object(
            service.repository, "update_status", side_effect=fake_update_status
        ) as mock_update,
    ):
        result = await service.get_activity("evt-canc-2")

    mock_update.assert_awaited_once_with(act_scheduled, ActivityStatus.CANCELLED)
    assert result.activity_status == ActivityStatus.CANCELLED
    assert result.title == "Feria Cancelada"


@pytest.mark.anyio
async def test_activity_service_get_activity_transitions_to_cancelled_on_not_found_404() -> (
    None
):
    """Valida que get_activity transicione a CANCELLED si Calendar retorna 404 (CalendarEventNotFoundError)."""
    mock_db = AsyncMock()
    mock_calendar_service = MagicMock()
    now = datetime.now(UTC)

    act_scheduled = Activity(
        id_activity="evt-404",
        activity_start_datetime=now + timedelta(days=3),
        activity_end_datetime=now + timedelta(days=3, hours=2),
        activity_type=ActivityType.FAIR,
        activity_status=ActivityStatus.SCHEDULED,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )

    mock_calendar_service.get_event.side_effect = CalendarEventNotFoundError(
        "Evento evt-404 no encontrado en Google Calendar."
    )

    service = ActivityService(mock_db, mock_calendar_service)

    async def fake_update_status(act: Activity, new_status: ActivityStatus) -> Activity:
        act.activity_status = new_status
        return act

    with (
        patch.object(service.repository, "get_by_id", return_value=act_scheduled),
        patch.object(
            service.repository, "update_status", side_effect=fake_update_status
        ) as mock_update,
    ):
        result = await service.get_activity("evt-404")

    mock_update.assert_awaited_once_with(act_scheduled, ActivityStatus.CANCELLED)
    assert result.activity_status == ActivityStatus.CANCELLED


@pytest.mark.anyio
async def test_activity_service_get_activity_preserves_status_on_transient_error() -> (
    None
):
    """Valida que get_activity NO modifique el estado ante fallos de red o errores HTTP transitorios (502/503)."""
    mock_db = AsyncMock()
    mock_calendar_service = MagicMock()
    now = datetime.now(UTC)

    act_scheduled = Activity(
        id_activity="evt-transient",
        activity_start_datetime=now + timedelta(days=4),
        activity_end_datetime=now + timedelta(days=4, hours=2),
        activity_type=ActivityType.FAIR,
        activity_status=ActivityStatus.SCHEDULED,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )

    mock_calendar_service.get_event.side_effect = RuntimeError(
        "503 Service Unavailable"
    )

    service = ActivityService(mock_db, mock_calendar_service)

    with (
        patch.object(service.repository, "get_by_id", return_value=act_scheduled),
        patch.object(service.repository, "update_status") as mock_update,
    ):
        result = await service.get_activity("evt-transient")

    mock_update.assert_not_called()
    assert result.activity_status == ActivityStatus.SCHEDULED


@pytest.mark.anyio
async def test_activity_service_update_activity_reschedules_finished_to_scheduled() -> (
    None
):
    """Valida que actualizar una actividad FINISHED con fechas futuras la reactive a SCHEDULED."""
    mock_db, mock_cal = AsyncMock(), MagicMock()
    now = datetime.now(UTC)
    act_finished = Activity(
        id_activity="evt-resched",
        activity_start_datetime=now - timedelta(days=2),
        activity_end_datetime=now - timedelta(days=1),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.FINISHED,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )

    update_dto = ActivityUpdate(
        start_datetime=now + timedelta(days=5),
        end_datetime=now + timedelta(days=5, hours=2),
    )

    mock_cal.update_event.return_value = CalendarEventResponse(
        id="evt-resched",
        summary="Charla Reprogramada",
        start_time=update_dto.start_datetime,
        end_time=update_dto.end_datetime,
        status="confirmed",
    )

    service = ActivityService(mock_db, mock_cal)
    with (
        patch.object(service.repository, "get_by_id", return_value=act_finished),
        patch.object(service.repository, "update", side_effect=lambda a: a),
    ):
        result = await service.update_activity("evt-resched", update_dto)

    assert result.activity_status == ActivityStatus.SCHEDULED
    assert act_finished.activity_status == ActivityStatus.SCHEDULED


@pytest.mark.anyio
async def test_activity_service_get_activity_transitions_finished_to_cancelled() -> (
    None
):
    """Valida que get_activity cancele una actividad persistida como FINISHED si Calendar reporta cancelled."""
    mock_db, mock_cal = AsyncMock(), MagicMock()
    now = datetime.now(UTC)
    act_finished = Activity(
        id_activity="evt-fin-to-canc",
        activity_start_datetime=now - timedelta(days=5),
        activity_end_datetime=now - timedelta(days=4),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.FINISHED,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )

    mock_cal.get_event.return_value = CalendarEventResponse(
        id="evt-fin-to-canc",
        summary="Evento Cancelado a posteriori",
        start_time=act_finished.activity_start_datetime,
        end_time=act_finished.activity_end_datetime,
        status="cancelled",
    )

    service = ActivityService(mock_db, mock_cal)

    async def fake_update_status(act: Activity, new_status: ActivityStatus) -> Activity:
        act.activity_status = new_status
        return act

    with (
        patch.object(service.repository, "get_by_id", return_value=act_finished),
        patch.object(
            service.repository, "update_status", side_effect=fake_update_status
        ) as mock_update,
    ):
        result = await service.get_activity("evt-fin-to-canc")

    mock_update.assert_awaited_once_with(act_finished, ActivityStatus.CANCELLED)
    assert result.activity_status == ActivityStatus.CANCELLED


@pytest.mark.anyio
async def test_update_activity_rejects_single_date_creating_invalid_range() -> None:
    """Verifica que actualizar una sola fecha generando un rango invertido lance HTTPException(400) sin llamar a Calendar."""
    mock_db, mock_cal = AsyncMock(), MagicMock()
    now = datetime.now(UTC)
    existing_act = Activity(
        id_activity="evt-date-check",
        activity_start_datetime=now + timedelta(days=2),
        activity_end_datetime=now + timedelta(days=2, hours=2),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.SCHEDULED,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )

    update_dto = ActivityUpdate(
        start_datetime=now + timedelta(days=2, hours=3),
    )

    service = ActivityService(mock_db, mock_cal)
    with (
        patch.object(service.repository, "get_by_id", return_value=existing_act),
        pytest.raises(HTTPException) as exc_info,
    ):
        await service.update_activity("evt-date-check", update_dto)

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    assert (
        "La fecha/hora de término debe ser estrictamente posterior"
        in exc_info.value.detail
    )
    mock_cal.update_event.assert_not_called()


@pytest.mark.anyio
async def test_update_activity_rejects_end_datetime_prior_to_start() -> None:
    """Verifica que actualizar solo end_datetime antes del inicio existente lance HTTPException(400)."""
    mock_db, mock_cal = AsyncMock(), MagicMock()
    now = datetime.now(UTC)
    existing_act = Activity(
        id_activity="evt-date-check-2",
        activity_start_datetime=now + timedelta(days=2),
        activity_end_datetime=now + timedelta(days=2, hours=2),
        activity_type=ActivityType.TALK,
        activity_status=ActivityStatus.SCHEDULED,
        activity_hourly_payment=20000,
        activity_id_coordinator=1,
    )

    update_dto = ActivityUpdate(
        end_datetime=now + timedelta(days=1),
    )

    service = ActivityService(mock_db, mock_cal)
    with (
        patch.object(service.repository, "get_by_id", return_value=existing_act),
        pytest.raises(HTTPException) as exc_info,
    ):
        await service.update_activity("evt-date-check-2", update_dto)

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    mock_cal.update_event.assert_not_called()
