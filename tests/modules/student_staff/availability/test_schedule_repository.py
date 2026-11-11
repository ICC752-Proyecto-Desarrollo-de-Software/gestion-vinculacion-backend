"""Pruebas de las consultas y mutaciones del repositorio de horarios."""

from datetime import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.modules.student_staff.models.academic_schedule_model import AcademicSchedule
from app.modules.student_staff.repositories.schedule_repository import (
    get_schedule_by_staff_and_period,
    get_schedules_by_staff_ids_and_period,
    get_staff_members_by_filters,
    get_student_staff_by_email,
    save_or_replace_schedule,
    update_schedule_comments_only,
)
from app.modules.student_staff.schemas.schedule_schema import ClassBlockCreate

GET_USER = (
    "app.modules.student_staff.repositories.schedule_repository."
    "auth_repository.get_user_by_email"
)
GET_SCHEDULE = (
    "app.modules.student_staff.repositories.schedule_repository."
    "get_schedule_by_staff_and_period"
)


def _result(items: list) -> MagicMock:
    """Simula un Result de SQLAlchemy con scalars().all()/first()."""
    result = MagicMock()
    result.scalars.return_value.all.return_value = items
    result.scalars.return_value.first.return_value = items[0] if items else None
    return result


def _session(items: list) -> AsyncMock:
    """Sesión asíncrona simulada que devuelve los registros indicados."""
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_result(items))
    return session


def _block_create(weekday: int = 1) -> ClassBlockCreate:
    """Construye un bloque de clase válido para persistir."""
    return ClassBlockCreate(
        block_subject_name="Cálculo I",
        block_subject_code="MAT101",
        block_weekday=weekday,
        block_start_time=time(8, 0),
        block_end_time=time(9, 30),
    )


@pytest.mark.anyio
async def test_get_student_staff_by_email_without_user() -> None:
    """Si el correo no existe, no se consulta el perfil de laborante."""
    session = AsyncMock()

    with patch(GET_USER, new_callable=AsyncMock) as mock_get_user:
        mock_get_user.return_value = None
        result = await get_student_staff_by_email(session, "nadie@ufromail.cl")

    assert result is None
    session.execute.assert_not_called()


@pytest.mark.anyio
async def test_get_student_staff_by_email_returns_profile() -> None:
    """Con un usuario existente se devuelve su perfil de laborante."""
    staff = SimpleNamespace(id_staff=1)
    session = _session([staff])

    with patch(GET_USER, new_callable=AsyncMock) as mock_get_user:
        mock_get_user.return_value = SimpleNamespace(id_user=10)
        result = await get_student_staff_by_email(session, "ana@ufromail.cl")

    assert result is staff
    session.execute.assert_awaited_once()


@pytest.mark.anyio
async def test_get_schedule_by_staff_and_period_returns_schedule() -> None:
    """Devuelve el primer horario encontrado para el periodo."""
    schedule = SimpleNamespace(id_schedule=7)
    session = _session([schedule])

    result = await get_schedule_by_staff_and_period(session, 1, 2026, 2)

    assert result is schedule


@pytest.mark.anyio
async def test_get_schedule_by_staff_and_period_without_match() -> None:
    """Sin coincidencias devuelve None."""
    session = _session([])

    assert await get_schedule_by_staff_and_period(session, 1, 2026, 2) is None


@pytest.mark.anyio
async def test_get_schedules_by_staff_ids_and_period_empty_ids() -> None:
    """Sin IDs no se ejecuta ninguna consulta."""
    session = AsyncMock()

    result = await get_schedules_by_staff_ids_and_period(session, [], 2026, 2)

    assert result == {}
    session.execute.assert_not_called()


@pytest.mark.anyio
async def test_get_schedules_by_staff_ids_and_period_groups_by_staff() -> None:
    """Los horarios se indexan por el ID del laborante."""
    first = SimpleNamespace(schedule_id_staff=1)
    second = SimpleNamespace(schedule_id_staff=2)
    session = _session([first, second])

    result = await get_schedules_by_staff_ids_and_period(session, [1, 2], 2026, 2)

    assert result == {1: first, 2: second}


@pytest.mark.anyio
async def test_get_staff_members_by_filters_reports_missing_ids() -> None:
    """Los IDs solicitados que no se encuentran se informan como faltantes."""
    first = SimpleNamespace(id_staff=1)
    second = SimpleNamespace(id_staff=2)
    session = _session([first, second])

    staff, missing = await get_staff_members_by_filters(session, staff_ids=[1, 2, 3])

    assert staff == [first, second]
    assert missing == [3]
    compiled = str(session.execute.await_args.args[0])
    assert "student_staff.staff_status" in compiled
    assert "student_staff.id_staff" in compiled


@pytest.mark.anyio
async def test_get_staff_members_by_filters_without_staff_ids() -> None:
    """Sin filtro de IDs no hay faltantes."""
    session = _session([SimpleNamespace(id_staff=1)])

    staff, missing = await get_staff_members_by_filters(session)

    assert len(staff) == 1
    assert missing == []


@pytest.mark.anyio
async def test_get_staff_members_by_filters_filters_by_degree() -> None:
    """El filtro por carrera usa la columna staff_id_degree."""
    session = _session([])

    await get_staff_members_by_filters(session, degree_ids=[3])

    compiled = str(session.execute.await_args.args[0])
    assert "student_staff.staff_id_degree" in compiled


@pytest.mark.anyio
async def test_get_staff_members_by_filters_joins_degrees_for_faculty() -> None:
    """El filtro por facultad requiere unir con la tabla degrees."""
    session = _session([])

    await get_staff_members_by_filters(session, faculty_ids=[5])

    compiled = str(session.execute.await_args.args[0])
    assert "JOIN degrees" in compiled
    assert "degrees.degree_id_faculty" in compiled


@pytest.mark.anyio
async def test_save_or_replace_schedule_replaces_existing_blocks() -> None:
    """Si el horario existe se eliminan sus bloques y se agregan los nuevos."""
    session = AsyncMock()
    session.add = MagicMock()
    session.add_all = MagicMock()
    session.flush = AsyncMock()
    existing = SimpleNamespace(id_schedule=7, schedule_comments="viejo")

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = existing
        result = await save_or_replace_schedule(
            session, 1, 2026, 2, [_block_create()], "nuevo"
        )

    assert result is existing
    assert existing.schedule_comments == "nuevo"
    session.execute.assert_awaited_once()
    session.add.assert_not_called()
    session.add_all.assert_called_once()
    assert len(session.add_all.call_args.args[0]) == 1


@pytest.mark.anyio
async def test_save_or_replace_schedule_keeps_comments_when_none() -> None:
    """Un comentario None no borra el comentario existente."""
    session = AsyncMock()
    session.add = MagicMock()
    session.add_all = MagicMock()
    session.flush = AsyncMock()
    existing = SimpleNamespace(id_schedule=7, schedule_comments="viejo")

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = existing
        await save_or_replace_schedule(session, 1, 2026, 2, [], None)

    assert existing.schedule_comments == "viejo"


@pytest.mark.anyio
async def test_save_or_replace_schedule_creates_new_schedule() -> None:
    """Si no existe horario se crea uno nuevo para el periodo."""
    session = AsyncMock()
    session.add = MagicMock()
    session.add_all = MagicMock()
    session.flush = AsyncMock()

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        result = await save_or_replace_schedule(session, 1, 2026, 2, [_block_create()])

    assert isinstance(result, AcademicSchedule)
    assert result.schedule_id_staff == 1
    assert result.schedule_year == 2026
    assert result.schedule_semester == 2
    session.add.assert_called_once_with(result)
    session.flush.assert_awaited_once()
    session.add_all.assert_called_once()


@pytest.mark.anyio
async def test_update_schedule_comments_only_without_schedule() -> None:
    """Sin horario registrado no se actualiza nada."""
    session = AsyncMock()

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        result = await update_schedule_comments_only(session, 1, 2026, 2, "nota")

    assert result is None


@pytest.mark.anyio
async def test_update_schedule_comments_only_updates_comments() -> None:
    """Con horario existente se reemplaza el comentario."""
    session = AsyncMock()
    existing = SimpleNamespace(schedule_comments="viejo")

    with patch(GET_SCHEDULE, new_callable=AsyncMock) as mock_get:
        mock_get.return_value = existing
        result = await update_schedule_comments_only(session, 1, 2026, 2, None)

    assert result is existing
    assert existing.schedule_comments is None
