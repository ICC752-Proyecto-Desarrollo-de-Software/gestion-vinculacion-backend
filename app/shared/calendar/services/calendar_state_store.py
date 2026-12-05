"""Almacén ligero en memoria para el estado de sincronización incremental de Google Calendar.

Mantiene el último `nextSyncToken` obtenido por el webhook de notificaciones push
para evitar escaneos completos en cada notificación sin requerir cambios de esquema en BD.

Limitaciones operativas del almacenamiento en memoria:
    - Volatilidad ante reinicios: el `sync_token` se pierde cuando el proceso se
      reinicia o despliega.
    - Aislamiento por worker: en despliegues multi-worker (por ejemplo, múltiples
      procesos Uvicorn/Gunicorn), cada worker mantiene su propia instancia en memoria
      sin estado compartido.
    - Degradación segura: la ausencia o pérdida del `sync_token` deriva de forma segura
      en una sincronización completa (full sync) sin riesgo de corrupción de datos.
    - Evolución recomendada: migrar la persistencia del `sync_token` a base de datos
      o Redis mediante un cambio de esquema dedicado cuando se requiera estado compartido
      entre múltiples workers o persistencia entre reinicios.
"""

import threading


class CalendarStateStore:
    """Almacén thread-safe en memoria para el `sync_token` de Google Calendar.

    Tradeoff operativo:
        - Provee acceso seguro entre hilos dentro de un mismo proceso mediante `threading.Lock`,
          pero no persiste entre reinicios ni se comparte entre workers en despliegues
          multi-worker.
        - Si el token no está disponible tras un reinicio o en un worker distinto, el flujo
          de sincronización realiza un fallback seguro a full sync sin corrupción de datos.
        - Para entornos con múltiples workers o alta disponibilidad de estado incremental,
          se recomienda persistir este token en BD o Redis en un cambio de esquema dedicado.
    """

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
