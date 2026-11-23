"""Servicio desacoplado para la generación de objetos iCalendar (RFC 5545).

Provee la construcción determinista y pura de buffers `.ics` para eventos VEVENT
utilizados en invitaciones y notificaciones de calendario, sin dependencias de base de datos.
"""

import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

SANTIAGO_TZ = ZoneInfo("America/Santiago")


def _to_utc_str(dt: datetime) -> str:
    """Convierte un datetime a cadena UTC en formato RFC 5545 (YYYYMMDDTHHMMSSZ)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SANTIAGO_TZ)
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _escape_text(value: str) -> str:
    """Escapa caracteres especiales para propiedades de texto según RFC 5545 §3.3.11."""
    if not value:
        return ""
    escaped = value.replace("\\", "\\\\")
    escaped = escaped.replace(";", r"\;")
    escaped = escaped.replace(",", r"\,")
    escaped = escaped.replace("\r\n", r"\n").replace("\r", r"\n").replace("\n", r"\n")
    return escaped


def _fold_line(line: str, max_octets: int = 75) -> str:
    """Pliega una línea que excede max_octets respetando fronteras UTF-8 según RFC 5545 §3.1."""
    encoded = line.encode("utf-8")
    if len(encoded) <= max_octets:
        return line

    chunks: list[str] = []
    current_limit = max_octets
    current_line = line

    while current_line:
        encoded = current_line.encode("utf-8")
        if len(encoded) <= current_limit:
            chunks.append(current_line)
            break

        cut_bytes = encoded[:current_limit]
        prefix = cut_bytes.decode("utf-8", errors="ignore")
        if not prefix:
            prefix = current_line[0]

        chunks.append(prefix)
        current_line = current_line[len(prefix) :]
        current_limit = max_octets - 1

    return "\r\n ".join(chunks)


class ICalendarService:
    """Generador puro de archivos de calendario iCalendar (RFC 5545)."""

    @classmethod
    def build_event_ics(
        cls,
        *,
        activity_id: str | None,
        title: str,
        start_datetime: datetime,
        end_datetime: datetime,
        description: str = "",
        location: str = "",
        coordinator_name: str | None = None,
        coordinator_email: str | None = None,
        staff_name: str | None = None,
        staff_email: str | None = None,
        dtstamp: datetime | None = None,
    ) -> bytes:
        """Construye un buffer `.ics` RFC 5545 con un componente VEVENT.

        Args:
            activity_id: Identificador de la actividad para el UID.
            title: Título de la actividad (SUMMARY).
            start_datetime: Fecha y hora de inicio.
            end_datetime: Fecha y hora de término.
            description: Descripción detallada en texto plano.
            location: Ubicación física o enlace virtual.
            coordinator_name: Nombre del coordinador organizador.
            coordinator_email: Correo electrónico del coordinador.
            staff_name: Nombre del participante/laborante.
            staff_email: Correo electrónico del participante.
            dtstamp: Timestamp de generación del evento (por defecto ahora UTC).

        Returns:
            bytes: Contenido iCalendar codificado en UTF-8 con saltos CRLF.
        """
        lines = cls._build_calendar_lines(
            activity_id=activity_id,
            title=title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            description=description,
            location=location,
            coordinator_name=coordinator_name,
            coordinator_email=coordinator_email,
            staff_name=staff_name,
            staff_email=staff_email,
            dtstamp=dtstamp,
        )
        folded = [_fold_line(line) for line in lines]
        return ("\r\n".join(folded) + "\r\n").encode("utf-8")

    @classmethod
    def _build_calendar_lines(
        cls,
        *,
        activity_id: str | None,
        title: str,
        start_datetime: datetime,
        end_datetime: datetime,
        description: str,
        location: str,
        coordinator_name: str | None,
        coordinator_email: str | None,
        staff_name: str | None,
        staff_email: str | None,
        dtstamp: datetime | None,
    ) -> list[str]:
        """Ensambla las líneas canónicas sin plegar de VCALENDAR y VEVENT."""
        stamp_str = _to_utc_str(dtstamp or datetime.now(UTC))
        start_str = _to_utc_str(start_datetime)
        end_str = _to_utc_str(end_datetime)
        uid_val = activity_id or str(uuid.uuid4())
        clean_title = title.replace("\r", " ").replace("\n", " ").strip()

        lines = [
            "BEGIN:VCALENDAR",
            "PRODID:-//UFRO//Gestion Vinculacion Temprana//ES",
            "VERSION:2.0",
            "CALSCALE:GREGORIAN",
            "METHOD:REQUEST",
            "BEGIN:VEVENT",
            f"UID:{uid_val}@vinculacion.ufrontera.cl",
            f"DTSTAMP:{stamp_str}",
            f"DTSTART:{start_str}",
            f"DTEND:{end_str}",
            "STATUS:CONFIRMED",
            "SEQUENCE:0",
            f"SUMMARY:{_escape_text(clean_title)}",
        ]
        if description:
            lines.append(f"DESCRIPTION:{_escape_text(description)}")
        if location:
            clean_location = location.replace("\r", " ").replace("\n", " ").strip()
            lines.append(f"LOCATION:{_escape_text(clean_location)}")
        if coordinator_email:
            lines.append(cls._format_organizer(coordinator_name, coordinator_email))
        if staff_email:
            lines.append(cls._format_attendee(staff_name, staff_email))
        lines.extend(["END:VEVENT", "END:VCALENDAR"])
        return lines

    @staticmethod
    def _format_organizer(name: str | None, email: str) -> str:
        """Formatea la cabecera ORGANIZER."""
        if name:
            clean_name = name.replace('"', "").strip()
            return f'ORGANIZER;CN="{clean_name}":mailto:{email.strip()}'
        return f"ORGANIZER:mailto:{email.strip()}"

    @staticmethod
    def _format_attendee(name: str | None, email: str) -> str:
        """Formatea la cabecera ATTENDEE para el participante."""
        base = "ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;PARTSTAT=ACCEPTED"
        if name:
            clean_name = name.replace('"', "").strip()
            return f'{base};CN="{clean_name}":mailto:{email.strip()}'
        return f"{base}:mailto:{email.strip()}"
