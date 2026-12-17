"""Programador asíncrono para la sincronización periódica del estado de actividades.

Ejecuta una tarea recurrente en segundo plano sincronizada con el minuto 1 de cada hora
en la zona horaria de Santiago (America/Santiago) para actualizar masivamente a 'finalizada'
aquellas actividades cuya fecha de término haya expirado.
"""

import asyncio
from datetime import datetime, timedelta
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database.session import SessionLocal
from app.modules.activities.repositories.activity_repository import ActivityRepository
from app.shared.time_utils import SANTIAGO_TZ, ensure_santiago


def compute_seconds_until_next_minute_one(now: datetime | None = None) -> float:
    """Calcula la cantidad de segundos a esperar hasta el próximo minuto 1 de una hora en Santiago.

    Args:
        now (datetime | None): Fecha y hora base. Si es None, utiliza la hora actual en SANTIAGO_TZ.

    Returns:
        float: Segundos positivos restantes hasta el instante HH:01:00.000000.
    """
    current_time = (
        ensure_santiago(now) if now is not None else datetime.now(SANTIAGO_TZ)
    )

    candidate = current_time.replace(minute=1, second=0, microsecond=0)
    if candidate <= current_time:
        candidate = (current_time + timedelta(hours=1)).replace(
            minute=1, second=0, microsecond=0
        )

    diff = (candidate - current_time).total_seconds()
    return max(diff, 0.0)


class ActivityStatusScheduler:
    """Coordinador de sincronización periódica para actualización de estado de actividades."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        """Inicializa el scheduler con la fábrica de sesiones asíncronas.

        Args:
            session_factory (async_sessionmaker[AsyncSession] | None): Fábrica de sesiones de SQLAlchemy.
        """
        self._session_factory = session_factory or SessionLocal
        self._loop_task: asyncio.Task[Any] | None = None

    async def sync_expired_activities(self) -> int:
        """Ejecuta una pasada inmediata de actualización sobre la base de datos.

        Returns:
            int: Cantidad de actividades actualizadas a estado 'finalizada'.
        """
        async with self._session_factory() as session:
            repo = ActivityRepository(session)
            updated_count = await repo.update_expired_activities_status()
            if updated_count > 0:
                logger.info(
                    f"Sincronización de actividades: {updated_count} actividades vencidas actualizadas a 'finalizada'."
                )
            else:
                logger.debug(
                    "Sincronización de actividades: sin actividades vencidas por actualizar."
                )
            return updated_count

    async def _run_loop(self) -> None:
        """Bucle en segundo plano que ejecuta la sincronización periódica en el minuto 1 de cada hora."""
        logger.info(
            "Iniciando bucle periódico de sincronización de estados de actividades (a las *:01)."
        )
        while True:
            try:
                sleep_seconds = compute_seconds_until_next_minute_one()
                logger.debug(
                    f"ActivityStatusScheduler esperando {sleep_seconds:.1f} segundos hasta la próxima sincronización."
                )
                await asyncio.sleep(sleep_seconds)
                await self.sync_expired_activities()
            except asyncio.CancelledError:
                logger.info(
                    "Bucle de sincronización de estados de actividades cancelado."
                )
                break
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    f"Error inesperado en sincronización de estados de actividades: {exc}"
                )
                # Pausa de seguridad antes de reintentar en caso de fallo no controlado
                await asyncio.sleep(60)

    async def start(self) -> None:
        """Inicia el bucle en segundo plano si no se encuentra activo."""
        if self._loop_task is not None and not self._loop_task.done():
            logger.warning("ActivityStatusScheduler ya se encuentra en ejecución.")
            return

        self._loop_task = asyncio.create_task(self._run_loop())
        logger.info("ActivityStatusScheduler iniciado exitosamente.")

    async def stop(self) -> None:
        """Cancela limpiamente la tarea de fondo y espera su finalización."""
        if self._loop_task and not self._loop_task.done():
            logger.info("Deteniendo ActivityStatusScheduler...")
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
            logger.info("ActivityStatusScheduler detenido exitosamente.")
        self._loop_task = None


activity_status_scheduler = ActivityStatusScheduler()
