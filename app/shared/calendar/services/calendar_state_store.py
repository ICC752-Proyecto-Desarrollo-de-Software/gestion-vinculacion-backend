"""Almacén ligero en memoria para el estado de sincronización incremental de Google Calendar.

Mantiene el último `nextSyncToken` obtenido por el webhook de notificaciones push
para evitar escaneos completos en cada notificación sin requerir cambios de esquema en BD.
"""

import threading


class CalendarStateStore:
    """Almacén thread-safe en memoria para el `sync_token` de Google Calendar."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sync_token: str | None = None

    def get_sync_token(self) -> str | None:
        """Obtiene el último `sync_token` almacenado de forma segura entre hilos.

        Returns:
            str | None: Token de sincronización vigente o None si no hay estado previo.
        """
        with self._lock:
            return self._sync_token

    def set_sync_token(self, token: str | None) -> None:
        """Actualiza el `sync_token` almacenado de forma segura entre hilos.

        Args:
            token (str | None): Nuevo token de sincronización retornado por Google Calendar.
        """
        with self._lock:
            self._sync_token = token

    def clear(self) -> None:
        """Limpia el estado almacenado en memoria."""
        with self._lock:
            self._sync_token = None


calendar_state_store = CalendarStateStore()
