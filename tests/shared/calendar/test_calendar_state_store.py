"""Pruebas unitarias para CalendarStateStore."""

import concurrent.futures

from app.shared.calendar.services.calendar_state_store import CalendarStateStore


def test_calendar_state_store_lifecycle() -> None:
    """Valida lectura, actualización y limpieza del sync_token en memoria."""
    store = CalendarStateStore()
    assert store.get_sync_token() is None

    store.set_sync_token("token-abc-123")
    assert store.get_sync_token() == "token-abc-123"

    store.clear()
    assert store.get_sync_token() is None


def test_calendar_state_store_thread_safe() -> None:
    """Valida que lecturas y escrituras concurrentes no produzcan errores."""
    store = CalendarStateStore()

    def _worker(idx: int) -> str | None:
        store.set_sync_token(f"token-{idx}")
        return store.get_sync_token()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(_worker, range(20)))

    assert all(r is not None and r.startswith("token-") for r in results)
