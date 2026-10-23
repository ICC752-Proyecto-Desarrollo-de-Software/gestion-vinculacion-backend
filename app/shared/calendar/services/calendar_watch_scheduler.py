"""Manejador y programador automático para notificaciones push de Google Calendar.

Gestiona el registro inicial, renovación periódica (cada 5 días) y cancelación limpia
de la suscripción de eventos en Google Calendar según la variable de entorno GOOGLE_CALENDAR_WEBHOOK_URL.
"""

import asyncio
from typing import Any

from loguru import logger

from app.core.config import settings
from app.shared.calendar.services.calendar_service import CalendarService

# Intervalo de renovación: 5 días en segundos (las suscripciones de Google expiran a los 7 días)
RENEWAL_INTERVAL_SECONDS = 5 * 24 * 60 * 60


class CalendarWatchScheduler:
    """Clase para coordinar el ciclo de vida del canal de notificaciones push de Google Calendar."""

    def __init__(self) -> None:
        self._current_channel_id: str | None = None
        self._current_resource_id: str | None = None
        self._loop_task: asyncio.Task[Any] | None = None
        self._calendar_service: CalendarService | None = None

    async def _renew_loop(self) -> None:
        """Bucle en segundo plano que renueva la suscripción antes de su vencimiento."""
        while True:
            try:
                await asyncio.sleep(RENEWAL_INTERVAL_SECONDS)
                if not settings.GOOGLE_CALENDAR_WEBHOOK_URL:
                    break

                logger.info("Iniciando renovación periódica del canal de Google Calendar...")
                if self._calendar_service:
                    # Detener el canal anterior si existe
                    if self._current_channel_id and self._current_resource_id:
                        try:
                            self._calendar_service.stop_watch(
                                self._current_channel_id,
                                self._current_resource_id,
                            )
                        except (RuntimeError, ValueError, OSError) as stop_err:
                            logger.warning(
                                f"No se pudo detener canal previo durante renovación: {stop_err}"
                            )

                    # Registrar nuevo canal
                    res = self._calendar_service.watch_events(
                        callback_url=settings.GOOGLE_CALENDAR_WEBHOOK_URL,
                        token=settings.GOOGLE_CALENDAR_WEBHOOK_SECRET,
                    )
                    self._current_channel_id = res.channel_id
                    self._current_resource_id = res.resource_id
                    logger.info(
                        f"Canal de Google Calendar renovado exitosamente. Expiración: {res.expiration}"
                    )
            except asyncio.CancelledError:
                logger.info("Bucle de renovación de Google Calendar cancelado.")
                break
            except (RuntimeError, ValueError, OSError) as exc:
                logger.error(
                    f"Fallo al renovar canal de Google Calendar en bucle periódico: {exc}"
                )
                # Reintentar en 1 hora en caso de fallo transitorio
                await asyncio.sleep(3600)

    async def start(self, calendar_service: CalendarService) -> None:
        """Inicia la suscripción automática si la variable de entorno está presente.

        Args:
            calendar_service (CalendarService): Cliente de Google Calendar.
        """
        self._calendar_service = calendar_service
        webhook_url = settings.GOOGLE_CALENDAR_WEBHOOK_URL

        if not webhook_url:
            logger.info(
                "Suscripción automática de Google Calendar omitida: GOOGLE_CALENDAR_WEBHOOK_URL no configurada."
            )
            return

        try:
            logger.info(f"Registrando canal de notificaciones push en Google Calendar: {webhook_url}")
            res = self._calendar_service.watch_events(
                callback_url=webhook_url,
                token=settings.GOOGLE_CALENDAR_WEBHOOK_SECRET,
            )
            self._current_channel_id = res.channel_id
            self._current_resource_id = res.resource_id
            logger.info(
                f"Suscripción push registrada exitosamente. Canal={res.channel_id}, Expiración={res.expiration}"
            )

            # Iniciar tarea en segundo plano para renovación periódica
            self._loop_task = asyncio.create_task(self._renew_loop())
        except (RuntimeError, ValueError, OSError) as exc:
            logger.error(
                f"No se pudo registrar la suscripción push inicial en Google Calendar: {exc}"
            )

    async def stop(self) -> None:
        """Cancela la tarea de renovación y desuscribe el canal activo en Google Calendar."""
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass

        if (
            self._calendar_service
            and self._current_channel_id
            and self._current_resource_id
        ):
            try:
                logger.info(
                    f"Deteniendo canal de Google Calendar {self._current_channel_id}..."
                )
                self._calendar_service.stop_watch(
                    self._current_channel_id,
                    self._current_resource_id,
                )
            except (RuntimeError, ValueError, OSError) as exc:
                logger.warning(
                    f"No se pudo detener canal {self._current_channel_id} durante el cierre: {exc}"
                )

        self._current_channel_id = None
        self._current_resource_id = None


# Instancia singleton para el ciclo de vida de la aplicación
calendar_watch_scheduler = CalendarWatchScheduler()

