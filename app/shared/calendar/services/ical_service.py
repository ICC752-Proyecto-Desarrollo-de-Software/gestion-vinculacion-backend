"""Servicio desacoplado para la generación de objetos iCalendar (RFC 5545 / 5546 / 6868).

Provee la construcción pura de buffers `.ics` para eventos VEVENT utilizados en
invitaciones y notificaciones de calendario, sin dependencias de base de datos.
La salida es determinista cuando `activity_id` y `dtstamp` se entregan de forma
explícita; en caso contrario se generan `uuid4()` y `datetime.now(UTC)`.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from app.shared.time_utils import ensure_santiago

CalendarMethod = Literal["PUBLISH", "REQUEST"]


def _to_utc_str(dt: datetime) -> str:
    """Convierte un datetime a cadena UTC en formato RFC 5545 (YYYYMMDDTHHMMSSZ)."""
    return ensure_santiago(dt).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _strip_crlf(value: str, replacement: str = "") -> str:
    """Neutraliza saltos CR/LF para prevenir inyección de líneas en iCalendar."""
    return (
        value.replace("\r\n", replacement)
        .replace("\r", replacement)
        .replace("\n", replacement)
        .strip()
    )


def _escape_text(value: str) -> str:
    """Escapa caracteres especiales para propiedades de texto según RFC 5545 §3.3.11."""
    if not value:
        return ""
    escaped = value.replace("\\", "\\\\")
    escaped = escaped.replace(";", r"\;")
    escaped = escaped.replace(",", r"\,")
    escaped = escaped.replace("\r\n", r"\n").replace("\r", r"\n").replace("\n", r"\n")
    return escaped


def _escape_param_value(value: str) -> str:
    """Escapa valores de parámetros entrecomillados según RFC 6868 §3.1."""
    escaped = value.strip()
    escaped = escaped.replace("^", "^^")
    escaped = escaped.replace("\r\n", "^n").replace("\n", "^n").replace("\r", "")
    return escaped.replace('"', "^'")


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
        method: CalendarMethod = "PUBLISH",
        sequence: int = 0,
    ) -> bytes:
        """Construye un buffer `.ics` RFC 5545 con un componente VEVENT.

        Determinista cuando `activity_id` y `dtstamp` se entregan explícitamente;
        si faltan, genera `uuid4()` y `datetime.now(UTC)`.

        Raises:
            ValueError: Si `sequence < 0` o `method == "REQUEST"` sin `coordinator_email`.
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
            method=method,
            sequence=sequence,
        )
        folded = [_fold_line(line) for line in lines]
        return ("\r\n".join(folded) + "\r\n").encode("utf-8")

    @staticmethod
    def _validate_itip_inputs(
        sequence: int,
        method: CalendarMethod,
        coordinator_email: str | None,
    ) -> str:
        """Valida secuencia iTIP y correo del coordinador, retornando el correo saneado."""
        if sequence < 0:
            raise ValueError("El valor de sequence debe ser mayor o igual a 0.")
        clean_coord_email = _strip_crlf(coordinator_email) if coordinator_email else ""
        if method == "REQUEST" and not clean_coord_email:
            raise ValueError(
                "coordinator_email es obligatorio cuando method es 'REQUEST'."
            )
        return clean_coord_email

    @classmethod
    def _build_optional_event_lines(
        cls,
        *,
        description: str,
        location: str,
        coordinator_name: str | None,
        clean_coord_email: str,
        staff_name: str | None,
        staff_email: str | None,
    ) -> list[str]:
        """Genera las propiedades opcionales de VEVENT (descripción, lugar y participantes)."""
        lines: list[str] = []
        if description:
            lines.append(f"DESCRIPTION:{_escape_text(description)}")
        clean_location = _strip_crlf(location, " ") if location else ""
        if clean_location:
            lines.append(f"LOCATION:{_escape_text(clean_location)}")
        if clean_coord_email:
            lines.append(cls._format_organizer(coordinator_name, clean_coord_email))
        clean_staff_email = _strip_crlf(staff_email) if staff_email else ""
        if clean_staff_email:
            lines.append(cls._format_attendee(staff_name, clean_staff_email))
        return lines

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
        method: CalendarMethod = "PUBLISH",
        sequence: int = 0,
    ) -> list[str]:
        """Valida entradas y ensambla las líneas sin plegar de VCALENDAR y VEVENT."""
        clean_coord_email = cls._validate_itip_inputs(
            sequence, method, coordinator_email
        )
        uid_val = (_strip_crlf(activity_id) if activity_id else "") or str(uuid.uuid4())
        clean_title = _strip_crlf(title, " ")
        lines = [
            "BEGIN:VCALENDAR",
            "PRODID:-//UFRO//Gestion Vinculacion Temprana//ES",
            "VERSION:2.0",
            "CALSCALE:GREGORIAN",
            f"METHOD:{method}",
            "BEGIN:VEVENT",
            f"UID:{uid_val}@vinculacion.ufrontera.cl",
            f"DTSTAMP:{_to_utc_str(dtstamp or datetime.now(UTC))}",
            f"DTSTART:{_to_utc_str(start_datetime)}",
            f"DTEND:{_to_utc_str(end_datetime)}",
            "STATUS:CONFIRMED",
            f"SEQUENCE:{sequence}",
            f"SUMMARY:{_escape_text(clean_title)}",
        ]
        lines.extend(
            cls._build_optional_event_lines(
                description=description,
                location=location,
                coordinator_name=coordinator_name,
                clean_coord_email=clean_coord_email,
                staff_name=staff_name,
                staff_email=staff_email,
            )
        )
        lines.extend(["END:VEVENT", "END:VCALENDAR"])
        return lines

    @staticmethod
    def _format_organizer(name: str | None, email: str) -> str:
        """Formatea la cabecera ORGANIZER."""
        clean_name = _escape_param_value(name) if name else ""
        if clean_name:
            return f'ORGANIZER;CN="{clean_name}":mailto:{email}'
        return f"ORGANIZER:mailto:{email}"

    @staticmethod
    def _format_attendee(name: str | None, email: str) -> str:
        """Formatea la cabecera ATTENDEE para el participante."""
        base = "ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT"
        clean_name = _escape_param_value(name) if name else ""
        if clean_name:
            return f'{base};CN="{clean_name}":mailto:{email}'
        return f"{base}:mailto:{email}"
