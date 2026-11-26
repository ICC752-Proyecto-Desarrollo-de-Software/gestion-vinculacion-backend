"""Pruebas unitarias de la lógica de negocio de disponibilidad horaria."""

import io
from datetime import UTC, datetime, time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy.exc import IntegrityError

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.student_staff.schemas.schedule_schema import (
    AcademicScheduleResponse,
    AvailabilityCheckRequest,
    AvailabilityRangeItem,
    AvailabilityRangesCheckRequest,
    ClassBlockCreate,
)
from app.modules.student_staff.services.schedule_service import (
    MAX_SCHEDULE_FILE_SIZE,
    ScheduleService,
)
from app.shared.time_utils import SANTIAGO_TZ

GET_STAFF = (
    "app.modules.student_staff.services.schedule_service."
    "schedule_repository.get_student_staff_by_email"
)
GET_SCHEDULE = (
    "app.modules.student_staff.services.schedule_service."
    "schedule_repository.get_schedule_by_staff_and_period"
)
GET_STAFF_FILTERS = (
    "app.modules.student_staff.services.schedule_service."
    "schedule_repository.get_staff_members_by_filters"
)
GET_SCHEDULES_BATCH = (
    "app.modules.student_staff.services.schedule_service."
    "schedule_repository.get_schedules_by_staff_ids_and_period"
)
SAVE_SCHEDULE = (
    "app.modules.student_staff.services.schedule_service."
    "schedule_repository.save_or_replace_schedule"
)


def _make_session() -> AsyncMock:
    """Sesión asíncrona simulada con commit/rollback/expire controlables."""
    session = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.expire = MagicMock()
    return session


def _user() -> FirebaseUserSchema:
    """Usuario autenticado de prueba."""
    return FirebaseUserSchema(
        uid="uid-1",
        email="ana@ufromail.cl",
        name="Ana López",
    )


def _staff(
    staff_id: int = 1,
    name: str = "Ana",
    lastname: str = "López",
    email: str = "ana@ufromail.cl",
) -> SimpleNamespace:
    """Perfil de laborante con su usuario asociado."""
    return SimpleNamespace(
        id_staff=staff_id,
        user=SimpleNamespace(
            user_name=name,
            user_lastname=lastname,
            user_email=email,
        ),
    )


def _block(
    weekday: int,
    start: time,
    end: time,
    code: str = "MAT101",
    name: str = "Cálculo I",
) -> SimpleNamespace:
    """Bloque de clase con los atributos usados por el servicio."""
    return SimpleNamespace(
        block_subject_name=name,
        block_subject_code=code,
        block_weekday=weekday,
        block_start_time=start,
        block_end_time=end,
    )


def _block_create() -> ClassBlockCreate:
    """Bloque válido para actualizaciones manuales."""
    return ClassBlockCreate(
        block_subject_name="Cálculo I",
        block_subject_code="MAT101",
        block_weekday=1,
        block_start_time=time(8, 0),
        block_end_time=time(9, 30),
    )


def _persisted_schedule(schedule_id: int = 7) -> SimpleNamespace:
    """Horario persistido listo para serializar en la respuesta."""
    return SimpleNamespace(
        id_schedule=schedule_id,
        schedule_id_staff=1,
        schedule_semester=2,
        schedule_year=2026,
        schedule_uploaded_at=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
        schedule_comments=None,
        class_blocks=[],
    )


def _schedule_response() -> AcademicScheduleResponse:
    """Respuesta de horario usada en los flujos simulados."""
    return AcademicScheduleResponse.model_validate(_persisted_schedule())


@pytest.mark.anyio
async def test_get_staff_or_raise_without_profile() -> None:
    """Sin perfil de laborante se responde 404."""
    service = ScheduleService(_make_session())

    with patch(GET_STAFF, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        with pytest.raises(HTTPException) as exc:
            await service._get_staff_or_raise("nadie@ufromail.cl")

    assert exc.value.status_code == 404


@pytest.mark.anyio
async def test_get_staff_or_raise_returns_profile() -> None:
    """Con perfil registrado se devuelve el laborante."""
    service = ScheduleService(_make_session())
    staff = _staff()

    with patch(GET_STAFF, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = staff
        result = await service._get_staff_or_raise("ana@ufromail.cl")

    assert result is staff


@pytest.mark.anyio
async def test_commit_and_reload_success() -> None:
    """Tras el commit se recarga el horario y se serializa la respuesta."""
    session = _make_session()
    service = ScheduleService(session)
    schedule = SimpleNamespace(id_schedule=7)

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = _persisted_schedule()
        response = await service._commit_and_reload(schedule, 1, 2026, 2)

    assert response.id_schedule == 7
    session.commit.assert_awaited_once()
    session.expire.assert_called_once_with(schedule)


@pytest.mark.anyio
async def test_commit_and_reload_conflict_on_integrity_error() -> None:
    """Un IntegrityError al confirmar se traduce en 409 y rollback."""
    session = _make_session()
    session.commit.side_effect = IntegrityError("INSERT", {}, Exception("boom"))
    service = ScheduleService(session)

    with pytest.raises(HTTPException) as exc:
        await service._commit_and_reload(SimpleNamespace(), 1, 2026, 2)

    assert exc.value.status_code == 409
    session.rollback.assert_awaited_once()
    session.expire.assert_not_called()


@pytest.mark.anyio
async def test_commit_and_reload_missing_persisted_schedule() -> None:
    """Si el horario no se puede recargar se responde 500."""
    session = _make_session()
    service = ScheduleService(session)

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        with pytest.raises(HTTPException) as exc:
            await service._commit_and_reload(SimpleNamespace(), 1, 2026, 2)

    assert exc.value.status_code == 500


@pytest.mark.anyio
async def test_check_batch_availability_marks_overlaps_and_missing() -> None:
    """Detecta traslapes multi-día, ausencia de horario e IDs faltantes."""
    session = _make_session()
    service = ScheduleService(session)

    busy_staff = _staff(1, "Ana", "López", "ana@ufromail.cl")
    no_schedule_staff = SimpleNamespace(id_staff=2, user=None)
    free_staff = _staff(3, "Luis", "Soto", "luis@ufromail.cl")

    busy_schedule = SimpleNamespace(
        class_blocks=[_block(2, time(0, 30), time(1, 30), code="FIS101", name="Física")]
    )
    free_schedule = SimpleNamespace(class_blocks=[_block(2, time(5, 0), time(6, 0))])

    payload = AvailabilityCheckRequest(
        start_datetime=datetime(2026, 11, 9, 23, 0),
        end_datetime=datetime(2026, 11, 10, 1, 0),
        staff_ids=[1, 2, 3],
    )

    with (
        patch(GET_STAFF_FILTERS, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULES_BATCH, new_callable=AsyncMock) as mock_schedules,
    ):
        mock_staff.return_value = (
            [busy_staff, no_schedule_staff, free_staff],
            [99],
        )
        mock_schedules.return_value = {1: busy_schedule, 3: free_schedule}

        response = await service.check_batch_availability(payload)

    assert response.year == 2026
    assert response.semester == 2
    assert response.missing_staff_ids == [99]
    assert [result.id_staff for result in response.results] == [1, 2, 3]

    busy = response.results[0]
    assert busy.has_schedule is True
    assert busy.is_busy is True
    assert busy.staff_name == "Ana López"
    assert busy.staff_email == "ana@ufromail.cl"
    assert busy.overlapping_blocks[0].block_subject_code == "FIS101"

    without_schedule = response.results[1]
    assert without_schedule.has_schedule is False
    assert without_schedule.is_busy is False
    assert without_schedule.staff_name is None
    assert without_schedule.overlapping_blocks == []

    free = response.results[2]
    assert free.has_schedule is True
    assert free.is_busy is False

    mock_staff.assert_awaited_once_with(
        session, staff_ids=[1, 2, 3], degree_ids=None, faculty_ids=None
    )
    mock_schedules.assert_awaited_once_with(session, [1, 2, 3], 2026, 2)


@pytest.mark.anyio
async def test_check_batch_availability_uses_explicit_period() -> None:
    """El año y semestre explícitos tienen prioridad sobre la fecha."""
    session = _make_session()
    service = ScheduleService(session)

    payload = AvailabilityCheckRequest(
        start_datetime=datetime(2026, 11, 10, 10, 0),
        end_datetime=datetime(2026, 11, 10, 12, 0),
        year=2025,
        semester=1,
    )

    with (
        patch(GET_STAFF_FILTERS, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULES_BATCH, new_callable=AsyncMock) as mock_schedules,
    ):
        mock_staff.return_value = ([], [])
        mock_schedules.return_value = {}

        response = await service.check_batch_availability(payload)

    assert response.year == 2025
    assert response.semester == 1
    mock_schedules.assert_awaited_once_with(session, [], 2025, 1)


@pytest.mark.anyio
async def test_check_batch_availability_normalizes_to_santiago() -> None:
    """Las fechas UTC se devuelven normalizadas a Santiago."""
    session = _make_session()
    service = ScheduleService(session)

    payload = AvailabilityCheckRequest(
        start_datetime=datetime(2026, 11, 10, 13, 0, tzinfo=UTC),
        end_datetime=datetime(2026, 11, 10, 15, 0, tzinfo=UTC),
    )

    with (
        patch(GET_STAFF_FILTERS, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULES_BATCH, new_callable=AsyncMock) as mock_schedules,
    ):
        mock_staff.return_value = ([], [])
        mock_schedules.return_value = {}

        response = await service.check_batch_availability(payload)

    assert response.start_datetime.hour == 10
    assert response.start_datetime.tzinfo is SANTIAGO_TZ


@pytest.mark.anyio
async def test_check_availability_for_ranges_separates_results_by_range_id() -> None:
    """Los resultados se agrupan por identificador de rango sin mezclar traslapes."""
    session = _make_session()
    service = ScheduleService(session)

    busy_staff = _staff(1)
    busy_schedule = SimpleNamespace(
        class_blocks=[_block(2, time(0, 30), time(1, 30), code="FIS101", name="Física")]
    )
    payload = AvailabilityRangesCheckRequest(
        staff_ids=[1],
        ranges=[
            AvailabilityRangeItem(
                range_id="call-1",
                start_datetime=datetime(2026, 11, 9, 23, 0),
                end_datetime=datetime(2026, 11, 10, 1, 0),
            ),
            AvailabilityRangeItem(
                range_id="call-2",
                start_datetime=datetime(2026, 11, 11, 10, 0),
                end_datetime=datetime(2026, 11, 11, 12, 0),
            ),
        ],
    )

    with (
        patch(GET_STAFF_FILTERS, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULES_BATCH, new_callable=AsyncMock) as mock_schedules,
    ):
        mock_staff.return_value = ([busy_staff], [])
        mock_schedules.return_value = {1: busy_schedule}
        response = await service.check_availability_for_ranges(payload)

    assert set(response.results) == {"call-1", "call-2"}
    first = response.results["call-1"][0]
    second = response.results["call-2"][0]
    assert first.is_busy is True
    assert first.overlapping_blocks[0].block_subject_code == "FIS101"
    assert second.is_busy is False
    assert second.overlapping_blocks == []


@pytest.mark.anyio
async def test_check_availability_for_ranges_loads_schedules_once() -> None:
    """Varios rangos comparten una sola carga de personal y horarios."""
    session = _make_session()
    service = ScheduleService(session)
    payload = AvailabilityRangesCheckRequest(
        staff_ids=[1, 2],
        year=2026,
        semester=2,
        ranges=[
            AvailabilityRangeItem(
                range_id="r-1",
                start_datetime=datetime(2026, 11, 10, 9, 0),
                end_datetime=datetime(2026, 11, 10, 11, 0),
            ),
            AvailabilityRangeItem(
                range_id="r-2",
                start_datetime=datetime(2026, 11, 11, 9, 0),
                end_datetime=datetime(2026, 11, 11, 11, 0),
            ),
            AvailabilityRangeItem(
                range_id="r-3",
                start_datetime=datetime(2026, 11, 12, 9, 0),
                end_datetime=datetime(2026, 11, 12, 11, 0),
            ),
        ],
    )

    with (
        patch(GET_STAFF_FILTERS, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULES_BATCH, new_callable=AsyncMock) as mock_schedules,
    ):
        mock_staff.return_value = ([_staff(1), _staff(2)], [])
        mock_schedules.return_value = {}
        response = await service.check_availability_for_ranges(payload)

    assert list(response.results) == ["r-1", "r-2", "r-3"]
    assert mock_staff.await_count == 1
    assert mock_schedules.await_count == 1
    mock_schedules.assert_awaited_once_with(session, [1, 2], 2026, 2)


@pytest.mark.anyio
async def test_check_availability_for_ranges_derives_period_and_missing_staff() -> None:
    """Sin período explícito se deriva del primer rango y se reportan IDs ausentes."""
    session = _make_session()
    service = ScheduleService(session)
    payload = AvailabilityRangesCheckRequest(
        staff_ids=[2, 99],
        ranges=[
            AvailabilityRangeItem(
                range_id="single",
                start_datetime=datetime(2026, 3, 16, 10, 0),
                end_datetime=datetime(2026, 3, 16, 12, 0),
            ),
        ],
    )
    no_schedule_staff = SimpleNamespace(id_staff=2, user=None)

    with (
        patch(GET_STAFF_FILTERS, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULES_BATCH, new_callable=AsyncMock) as mock_schedules,
    ):
        mock_staff.return_value = ([no_schedule_staff], [99])
        mock_schedules.return_value = {}
        response = await service.check_availability_for_ranges(payload)

    assert response.year == 2026
    assert response.semester == 1
    assert response.missing_staff_ids == [99]
    result = response.results["single"][0]
    assert result.has_schedule is False
    assert result.is_busy is False
    assert result.staff_name is None
    mock_schedules.assert_awaited_once_with(session, [2], 2026, 1)


@pytest.mark.anyio
async def test_check_availability_for_ranges_groups_by_academic_period() -> None:
    """Los rangos en periodos distintos consultan horarios por periodo."""
    session = _make_session()
    service = ScheduleService(session)
    busy_schedule = SimpleNamespace(
        class_blocks=[
            _block(1, time(10, 30), time(11, 30), code="FIS101", name="Física")
        ]
    )
    free_schedule = SimpleNamespace(class_blocks=[])
    payload = AvailabilityRangesCheckRequest(
        staff_ids=[1],
        ranges=[
            AvailabilityRangeItem(
                range_id="first-semester",
                start_datetime=datetime(2026, 3, 16, 10, 0),
                end_datetime=datetime(2026, 3, 16, 12, 0),
            ),
            AvailabilityRangeItem(
                range_id="second-semester",
                start_datetime=datetime(2026, 8, 17, 10, 0),
                end_datetime=datetime(2026, 8, 17, 12, 0),
            ),
        ],
    )

    with (
        patch(GET_STAFF_FILTERS, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULES_BATCH, new_callable=AsyncMock) as mock_schedules,
    ):
        mock_staff.return_value = ([_staff(1)], [])
        mock_schedules.side_effect = [{1: busy_schedule}, {1: free_schedule}]
        response = await service.check_availability_for_ranges(payload)

    assert mock_staff.await_count == 1
    assert mock_schedules.await_count == 2
    assert [call.args[1:] for call in mock_schedules.await_args_list] == [
        ([1], 2026, 1),
        ([1], 2026, 2),
    ]
    assert list(response.results) == ["first-semester", "second-semester"]
    assert response.year == 2026
    assert response.semester == 1
    first = response.results["first-semester"][0]
    second = response.results["second-semester"][0]
    assert first.is_busy is True
    assert first.overlapping_blocks[0].block_subject_code == "FIS101"
    assert second.has_schedule is True
    assert second.is_busy is False


@pytest.mark.anyio
async def test_upload_schedule_rejects_unsupported_extension() -> None:
    """Solo se aceptan archivos .xlsx o .xls."""
    service = ScheduleService(_make_session())
    file = UploadFile(file=io.BytesIO(b"data"), filename="horario.pdf")

    with pytest.raises(HTTPException) as exc:
        await service.upload_schedule_excel(_user(), file, 2026, 2)

    assert exc.value.status_code == 400


@pytest.mark.anyio
async def test_upload_schedule_rejects_missing_filename() -> None:
    """Un archivo sin nombre se rechaza."""
    service = ScheduleService(_make_session())
    file = UploadFile(file=io.BytesIO(b"data"), filename=None)

    with pytest.raises(HTTPException) as exc:
        await service.upload_schedule_excel(_user(), file, 2026, 2)

    assert exc.value.status_code == 400


@pytest.mark.anyio
async def test_upload_schedule_rejects_oversized_file() -> None:
    """Los archivos sobre 5 MB se rechazan antes de parsearlos."""
    service = ScheduleService(_make_session())
    file = UploadFile(
        file=io.BytesIO(b"x" * (MAX_SCHEDULE_FILE_SIZE + 1)),
        filename="horario.xlsx",
    )

    with (
        patch.object(service, "_get_staff_or_raise", AsyncMock(return_value=_staff())),
        pytest.raises(HTTPException) as exc,
    ):
        await service.upload_schedule_excel(_user(), file, 2026, 2)

    assert exc.value.status_code == 400
    assert "5 MB" in exc.value.detail


@pytest.mark.anyio
async def test_upload_schedule_success() -> None:
    """Un archivo válido se parsea, persiste y recarga."""
    session = _make_session()
    service = ScheduleService(session)
    file = UploadFile(file=io.BytesIO(b"contenido"), filename="horario.xlsx")
    blocks = [_block_create()]
    updated = SimpleNamespace(id_schedule=7)
    response = _schedule_response()

    with (
        patch.object(service, "_get_staff_or_raise", AsyncMock(return_value=_staff())),
        patch.object(
            service, "parse_excel_schedule", return_value=blocks
        ) as mock_parse,
        patch(SAVE_SCHEDULE, new_callable=AsyncMock) as mock_save,
        patch.object(service, "_commit_and_reload", AsyncMock(return_value=response)),
    ):
        mock_save.return_value = updated
        result = await service.upload_schedule_excel(_user(), file, 2026, 2, "nota")

    assert result is response
    mock_parse.assert_called_once_with(b"contenido")
    mock_save.assert_awaited_once_with(session, 1, 2026, 2, blocks, "nota")


@pytest.mark.anyio
async def test_get_my_schedule_without_profile() -> None:
    """Sin perfil de laborante se responde 404."""
    service = ScheduleService(_make_session())

    with patch(GET_STAFF, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        with pytest.raises(HTTPException) as exc:
            await service.get_my_schedule(_user(), 2026, 2)

    assert exc.value.status_code == 404


@pytest.mark.anyio
async def test_get_my_schedule_without_schedule() -> None:
    """Sin horario para el periodo se responde 404."""
    service = ScheduleService(_make_session())

    with (
        patch(GET_STAFF, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_schedule,
    ):
        mock_staff.return_value = _staff()
        mock_schedule.return_value = None
        with pytest.raises(HTTPException) as exc:
            await service.get_my_schedule(_user(), 2026, 2)

    assert exc.value.status_code == 404


@pytest.mark.anyio
async def test_get_my_schedule_success() -> None:
    """Con horario registrado se devuelve la respuesta serializada."""
    service = ScheduleService(_make_session())

    with (
        patch(GET_STAFF, new_callable=AsyncMock) as mock_staff,
        patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_schedule,
    ):
        mock_staff.return_value = _staff()
        mock_schedule.return_value = _persisted_schedule()
        response = await service.get_my_schedule(_user(), 2026, 2)

    assert response.id_schedule == 7


@pytest.mark.anyio
async def test_get_schedule_by_staff_id_without_schedule() -> None:
    """Un laborante sin horario responde 404."""
    service = ScheduleService(_make_session())

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        with pytest.raises(HTTPException) as exc:
            await service.get_schedule_by_staff_id(5, 2026, 2)

    assert exc.value.status_code == 404


@pytest.mark.anyio
async def test_get_schedule_by_staff_id_success() -> None:
    """Un horario existente se devuelve serializado."""
    service = ScheduleService(_make_session())

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = _persisted_schedule()
        response = await service.get_schedule_by_staff_id(5, 2026, 2)

    assert response.id_schedule == 7


@pytest.mark.anyio
async def test_update_my_schedule_success() -> None:
    """La actualización manual persiste los bloques y recarga."""
    session = _make_session()
    service = ScheduleService(session)
    blocks = [_block_create()]
    updated = SimpleNamespace(id_schedule=7)
    response = _schedule_response()

    with (
        patch.object(service, "_get_staff_or_raise", AsyncMock(return_value=_staff())),
        patch(SAVE_SCHEDULE, new_callable=AsyncMock) as mock_save,
        patch.object(service, "_commit_and_reload", AsyncMock(return_value=response)),
    ):
        mock_save.return_value = updated
        result = await service.update_my_schedule(_user(), 2026, 2, blocks, "nota")

    assert result is response
    mock_save.assert_awaited_once_with(session, 1, 2026, 2, blocks, "nota")


@pytest.mark.anyio
async def test_update_schedule_comments_only_without_schedule() -> None:
    """Si no existe horario se responde 404."""
    service = ScheduleService(_make_session())

    with (
        patch.object(service, "_get_staff_or_raise", AsyncMock(return_value=_staff())),
        patch(
            "app.modules.student_staff.services.schedule_service."
            "schedule_repository.update_schedule_comments_only",
            new_callable=AsyncMock,
        ) as mock_update,
    ):
        mock_update.return_value = None
        with pytest.raises(HTTPException) as exc:
            await service.update_schedule_comments_only(_user(), 2026, 2, "nota")

    assert exc.value.status_code == 404


@pytest.mark.anyio
async def test_update_schedule_comments_only_success() -> None:
    """Con horario existente se confirma el cambio de comentario."""
    service = ScheduleService(_make_session())
    updated = SimpleNamespace(id_schedule=7)
    response = _schedule_response()

    with (
        patch.object(service, "_get_staff_or_raise", AsyncMock(return_value=_staff())),
        patch(
            "app.modules.student_staff.services.schedule_service."
            "schedule_repository.update_schedule_comments_only",
            new_callable=AsyncMock,
        ) as mock_update,
        patch.object(service, "_commit_and_reload", AsyncMock(return_value=response)),
    ):
        mock_update.return_value = updated
        result = await service.update_schedule_comments_only(_user(), 2026, 2, "nota")

    assert result is response


@pytest.mark.anyio
async def test_delete_schedule_comments_delegates_with_none() -> None:
    """Eliminar comentario equivale a actualizarlo con None."""
    service = ScheduleService(_make_session())
    response = _schedule_response()

    with patch.object(
        service,
        "update_schedule_comments_only",
        AsyncMock(return_value=response),
    ) as mock_update:
        result = await service.delete_schedule_comments(_user(), 2026, 2)

    assert result is response
    mock_update.assert_awaited_once_with(_user(), 2026, 2, None)
