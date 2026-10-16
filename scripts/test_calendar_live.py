"""Script de verificación en vivo para Google Calendar API.

Permite verificar de forma manual la conexión con los servidores de Google,
listar eventos existentes y agendar un evento de prueba en tiempo real.

Uso:
    py -m uv run python scripts/test_calendar_live.py
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path

# Asegurar que el directorio raíz del proyecto esté en sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import settings
from app.modules.calendar import (
    CalendarEventCreate,
    get_calendar_service,
)


def run_live_check():
    """Ejecuta una comprobación de conectividad y prueba de creación de eventos."""
    print("=" * 70)
    print(" COMPROBACIÓN DE INTEGRACIÓN: GOOGLE CALENDAR API")
    print("=" * 70)
    print(f"• Calendario objetivo (ID): {settings.GOOGLE_CALENDAR_ID}")
    print(f"• Archivo credenciales Firebase: {settings.FIREBASE_CREDENTIALS_PATH}")
    print(
        f"• Archivo credenciales Calendar: {settings.GOOGLE_CALENDAR_CREDENTIALS_PATH or '(Reutilizando Firebase)'}"
    )
    print("-" * 70)

    service = get_calendar_service()

    # 1. Comprobar inicialización del cliente
    print("\n1. Verificando credenciales y cliente de Google Calendar...")
    try:
        service.get_client()
        print("   [OK] Credenciales válidas y cliente de Google Calendar inicializado.")
    except (RuntimeError, ValueError, FileNotFoundError, OSError) as exc:
        print(f"   [AVISO] No se pudo inicializar el cliente: {exc}")
        print("\n--> PASO REQUERIDO:")
        print("    Copia tu archivo descargado de Google Cloud/Firebase a la raíz")
        print(
            "    con el nombre 'firebase-adminsdk.json' y vuelve a ejecutar este script."
        )
        sys.exit(0)

    # 2. Listar eventos existentes
    print("\n2. Consultando eventos en el calendario institucional...")
    try:
        event_list = service.list_events(max_results=5)
        print(
            f"   [OK] Conexión exitosa. Se encontraron {event_list.total_count} eventos agendados."
        )
        for idx, ev in enumerate(event_list.items, 1):
            print(
                f"        {idx}. {ev.summary} ({ev.start_time.strftime('%Y-%m-%d %H:%M')})"
            )
    except RuntimeError as exc:
        print(f"   [FALLO] Error al listar eventos: {exc}")
        print(
            "   (Verifica que la cuenta de servicio tenga permisos de lectura en el calendario)."
        )
        sys.exit(1)

    # 3. Crear un evento de prueba
    print("\n3. Creando evento de prueba temporal...")
    now = datetime.now()
    test_event_data = CalendarEventCreate(
        summary="[PRUEBA] Actividad de Vinculación Temprana",
        description="Evento de prueba creado automáticamente por el backend para validar la integración.",
        location="Campus Andrés Bello, UFRO, Temuco",
        start_time=now + timedelta(days=2, hours=10),
        end_time=now + timedelta(days=2, hours=12),
        attendees=["coordinador@ufrontera.cl"],
        time_zone="America/Santiago",
    )

    try:
        created = service.create_event(test_event_data)
        print("   [OK] Evento creado exitosamente en Google Calendar!")
        print(f"        ID del evento : {created.id}")
        print(f"        Resumen       : {created.summary}")
        print(f"        Horario       : {created.start_time} -> {created.end_time}")
        if created.html_link:
            print(f"        Enlace Web    : {created.html_link}")
            print(
                "\n        --> ¡Puedes abrir ese enlace en tu navegador para ver el evento en Google Calendar!"
            )
    except RuntimeError as exc:
        print(f"   [FALLO] Error al crear evento: {exc}")
        print(
            "   (Asegúrate de compartir el calendario con el email de la Service Account con permiso de 'Realizar cambios')."
        )
        sys.exit(1)

    print("\n" + "=" * 70)
    print(" ¡TODO EL FLUJO DE GOOGLE CALENDAR FUNCIONA CORRECTAMENTE! ")
    print("=" * 70)


if __name__ == "__main__":
    run_live_check()
