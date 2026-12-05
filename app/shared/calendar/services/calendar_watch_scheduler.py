"""Manejador y programador automático para notificaciones push de Google Calendar.

Gestiona el registro inicial, renovación periódica (cada 5 días) y cancelación limpia
de la suscripción de eventos en Google Calendar según la variable de entorno GOOGLE_CALENDAR_WEBHOOK_URL.
"""

import asyncio
import time
from typing import Any

from loguru import logger

from app.core.config import settings
from app.shared.calendar.schemas.calendar_schema import CalendarWatchResponse
from app.shared.calendar.services.calendar_service import CalendarError, CalendarService

# Intervalo por defecto de renovación si no se recibe fecha de expiración de Google (5 días)
DEFAULT_RENEWAL_INTERVAL_SECONDS = 5 * 24 * 60 * 60
# Margen de seguridad previo a la expiración para anticipar la renovación (24 horas)
EXPIRATION_SAFETY_MARGIN_SECONDS = 24 * 60 * 60
# Tiempo mínimo razonable de espera antes de renovar (1 hora)
MINIMUM_WAIT_SECONDS = 3600.0


def _calculate_sleep_duration(expiration_timestamp_ms: str | None) -> float:
    """Calcula el tiempo de espera en segundos hasta la próxima renovación del canal.

    Descuenta un margen de seguridad de 24 horas a la fecha de expiración informada por Google
    para evitar ventanas de pérdida de eventos. En caso de ausencia o error en el formato,
    aplica el intervalo por defecto de 5 días.

    Args:
        expiration_timestamp_ms (str | None): Timestamp en milisegundos Unix devuelto por Google.

    Returns:
        float: Cantidad de segundos a esperar antes de renovar el canal.
    """
    if not expiration_timestamp_ms:
        return DEFAULT_RENEWAL_INTERVAL_SECONDS

    try:
        expiration_seconds = float(expiration_timestamp_ms) / 1000.0
        now_seconds = time.time()
        time_to_expire = expiration_seconds - now_seconds

        sleep_duration = time_to_expire - EXPIRATION_SAFETY_MARGIN_SECONDS
        return max(sleep_duration, MINIMUM_WAIT_SECONDS)
    except (ValueError, TypeError) as exc:
        logger.warning(
            f"No se pudo parsear expiration '{expiration_timestamp_ms}': {exc}. Usando fallback."
        )
        return DEFAULT_RENEWAL_INTERVAL_SECONDS


def _resolve_loop_sleep_seconds(
    current_expiration: str | None,
    retry_after_failure: bool,
) -> float:
    """Determina los segundos de espera previos al siguiente intento de renovación."""
    if retry_after_failure:
        return MINIMUM_WAIT_SECONDS
    return _calculate_sleep_duration(current_expiration)


class CalendarWatchScheduler:
    """Clase para coordinar el ciclo de vida del canal de notificaciones push de Google Calendar."""

    def __init__(self) -> None:
        self._current_channel_id: str | None = None
        self._current_resource_id: str | None = None
        self._loop_task: asyncio.Task[Any] | None = None
        self._calendar_service: CalendarService | None = None

    def _get_webhook_secret(self) -> str:
        """Extrae el secreto de webhook configurado para registrar el canal."""
        secret = settings.GOOGLE_CALENDAR_WEBHOOK_SECRET
        if secret is None or not secret.get_secret_value().strip():
            raise RuntimeError("GOOGLE_CALENDAR_WEBHOOK_SECRET no configurado.")
        return secret.get_secret_value().strip()

    async def _register_channel(self, webhook_url: str) -> CalendarWatchResponse:
        """Registra un canal de notificaciones push en Google Calendar sin bloquear el event loop.

        Args:
            webhook_url (str): URL HTTPS pública a la cual Google enviará las notificaciones.

        Returns:
            CalendarWatchResponse: Respuesta estructurada con ID de canal, resourceId y fecha de expiración.

        Raises:
            RuntimeError: Si el servicio o el secreto no están disponibles o falla la suscripción.
        """
        if not self._calendar_service:
            raise RuntimeError("CalendarService no inicializado en el scheduler.")

        token = self._get_webhook_secret()
        logger.info(
            f"Registrando canal de notificaciones push en Google Calendar: {webhook_url}"
        )
        res = await asyncio.to_thread(
            self._calendar_service.watch_events,
            callback_url=webhook_url,
            token=token,
        )
        self._current_channel_id = res.channel_id
        self._current_resource_id = res.resource_id
        logger.info(
            f"Suscripción push registrada exitosamente. Canal={res.channel_id}, Expiración={res.expiration}"
        )
        return res

    async def _stop_channel(self, channel_id: str, resource_id: str) -> None:
        """Detiene un canal específico en Google Calendar de forma segura y no bloqueante."""
        if not self._calendar_service:
            return
        try:
            logger.info(f"Deteniendo canal de Google Calendar {channel_id}...")
            await asyncio.to_thread(
                self._calendar_service.stop_watch,
                channel_id,
                resource_id,
            )
        except (CalendarError, RuntimeError, ValueError, OSError) as exc:
            logger.warning(f"No se pudo detener canal {channel_id}: {exc}")

    async def _stop_active_channel(self) -> None:
        """Detiene el canal activo en Google Calendar y libera las referencias en memoria."""
        channel_id = self._current_channel_id
        resource_id = self._current_resource_id
        self._current_channel_id = None
        self._current_resource_id = None

        if channel_id and resource_id:
            await self._stop_channel(channel_id, resource_id)

    async def _renew_channel_once(self, webhook_url: str) -> str | None:
        """Renueva el canal push y detiene el canal anterior si fue reemplazado.

        Args:
            webhook_url (str): URL HTTPS pública para recibir las notificaciones.

        Returns:
            str | None: Timestamp de expiración en milisegundos del nuevo canal.
        """
        logger.info("Iniciando renovación periódica del canal de Google Calendar...")
        old_channel_id = self._current_channel_id
        old_resource_id = self._current_resource_id

        res = await self._register_channel(webhook_url)

        if old_channel_id and old_resource_id and old_channel_id != res.channel_id:
            await self._stop_channel(old_channel_id, old_resource_id)

        logger.info(
            f"Canal de Google Calendar renovado exitosamente. Nueva expiración: {res.expiration}"
        )
        return res.expiration

    async def _renew_loop(
        self,
        initial_expiration_ms: str | None,
        retry_after_failure: bool = False,
    ) -> None:
        """Bucle en segundo plano que renueva la suscripción antes de su vencimiento.

        Registra el nuevo canal antes de detener el anterior para evitar ventanas sin cobertura.

        Args:
            initial_expiration_ms (str | None): Timestamp de expiración inicial reportado por Google.
            retry_after_failure (bool): Si es True, usa MINIMUM_WAIT_SECONDS en la primera espera.
        """
        current_expiration = initial_expiration_ms

        while True:
            try:
                sleep_seconds = _resolve_loop_sleep_seconds(
                    current_expiration, retry_after_failure
                )
                retry_after_failure = False
                logger.debug(
                    f"Scheduler esperando {sleep_seconds:.1f} segundos hasta la próxima renovación del canal."
                )
                await asyncio.sleep(sleep_seconds)

                if not settings.GOOGLE_CALENDAR_WEBHOOK_URL:
                    break

                current_expiration = await self._renew_channel_once(
                    settings.GOOGLE_CALENDAR_WEBHOOK_URL
                )
            except asyncio.CancelledError:
                logger.info("Bucle de renovación de Google Calendar cancelado.")
                break
            except (CalendarError, RuntimeError, ValueError, OSError) as exc:
                logger.error(
                    f"Fallo al renovar canal de Google Calendar en bucle periódico: {exc}"
                )
                await asyncio.sleep(MINIMUM_WAIT_SECONDS)

    async def start(self, calendar_service: CalendarService) -> None:
        """Inicia la suscripción automática si la variable de entorno está configurada.

        Mantiene activo el bucle de renovación aunque el registro inicial falle, permitiendo
        recuperación automática ante indisponibilidad transitoria.

        Args:
            calendar_service (CalendarService): Cliente adaptador de Google Calendar.
        """
        self._calendar_service = calendar_service
        webhook_url = settings.GOOGLE_CALENDAR_WEBHOOK_URL

        if not webhook_url:
            logger.info(
                "Suscripción automática de Google Calendar omitida: GOOGLE_CALENDAR_WEBHOOK_URL no configurada."
            )
            return

        initial_expiration: str | None = None
        initial_failed = False
        try:
            res = await self._register_channel(webhook_url)
            initial_expiration = res.expiration
        except (CalendarError, RuntimeError, ValueError, OSError) as exc:
            initial_failed = True
            logger.error(
                f"No se pudo registrar la suscripción push inicial en Google Calendar: {exc}"
            )

        self._loop_task = asyncio.create_task(
            self._renew_loop(initial_expiration, retry_after_failure=initial_failed)
        )

    async def stop(self) -> None:
        """Cancela la tarea de renovación y desuscribe el canal activo en Google Calendar."""
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass

        await self._stop_active_channel()


# Instancia singleton para el ciclo de vida de la aplicación
calendar_watch_scheduler = CalendarWatchScheduler()
