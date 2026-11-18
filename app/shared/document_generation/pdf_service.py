"""Servicio transversal para la generación en memoria de constancias y documentos PDF.

Construye documentos oficiales con formato institucional UFRO utilizando ReportLab
directamente sobre buffers binarios (`io.BytesIO`) sin escribir archivos temporales en disco.
"""

import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

SANTIAGO_TZ = ZoneInfo("America/Santiago")

MONTH_NAMES_ES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


def format_full_date_es(dt: datetime) -> str:
    """Formatea un datetime en español formal (ej. '18 de noviembre de 2026')."""
    local_dt = (
        dt.replace(tzinfo=SANTIAGO_TZ)
        if dt.tzinfo is None
        else dt.astimezone(SANTIAGO_TZ)
    )
    month_name = MONTH_NAMES_ES[local_dt.month - 1]
    return f"{local_dt.day} de {month_name} de {local_dt.year}"


@dataclass(frozen=True)
class CertificateActivityItem:
    """Ítem de actividad acreditada para el desglose de la constancia PDF."""

    activity_date: str
    activity_type: str
    duration_hours: float


@dataclass(frozen=True)
class CertificatePdfPayload:
    """Datos estructurados para renderizar una constancia oficial de laborante."""

    folio: str
    issued_at: datetime
    student_full_name: str
    student_rut: str
    student_enrollment_number: str
    degree_name: str
    total_hours: float
    total_activities: int
    activities: Sequence[CertificateActivityItem]


class PdfGenerator:
    """Generador en memoria de constancias oficiales en formato PDF."""

    _UFRO_NAVY = colors.HexColor("#003366")
    _UFRO_ACCENT = colors.HexColor("#1F4E78")
    _BORDER_GRAY = colors.HexColor("#D9D9D9")
    _BG_LIGHT = colors.HexColor("#F5F7FA")

    @classmethod
    def generate_work_certificate(cls, payload: CertificatePdfPayload) -> io.BytesIO:
        """Compila la constancia de participación en memoria y retorna el buffer PDF.

        Args:
            payload (CertificatePdfPayload): Datos validados del estudiante, horas y folio.

        Returns:
            io.BytesIO: Buffer binario posicionado al inicio (`seek(0)`).
        """
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=letter,
            leftMargin=2.5 * cm,
            rightMargin=2.5 * cm,
            topMargin=2.2 * cm,
            bottomMargin=2.2 * cm,
            title=f"Constancia de Vinculación - {payload.folio}",
            author="Universidad de La Frontera - División de Vinculación Temprana",
        )

        styles = getSampleStyleSheet()

        header_inst_style = ParagraphStyle(
            "HeaderInst",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=15,
            alignment=TA_CENTER,
            textColor=cls._UFRO_NAVY,
        )
        header_sub_style = ParagraphStyle(
            "HeaderSub",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=13,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#444444"),
        )
        folio_style = ParagraphStyle(
            "FolioStyle",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9,
            alignment=TA_RIGHT,
            textColor=cls._UFRO_ACCENT,
        )
        title_style = ParagraphStyle(
            "CertTitle",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=20,
            alignment=TA_CENTER,
            textColor=cls._UFRO_NAVY,
            spaceAfter=14,
            spaceBefore=10,
        )
        body_style = ParagraphStyle(
            "CertBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=11,
            leading=16,
            alignment=TA_JUSTIFY,
            spaceAfter=12,
        )
        section_style = ParagraphStyle(
            "CertSection",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=14,
            textColor=cls._UFRO_NAVY,
            spaceBefore=8,
            spaceAfter=6,
        )
        footer_style = ParagraphStyle(
            "CertFooter",
            parent=styles["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=8.5,
            leading=11,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#555555"),
        )

        story = []

        # 1. Membrete institucional UFRO
        story.append(Paragraph("UNIVERSIDAD DE LA FRONTERA", header_inst_style))
        story.append(
            Paragraph(
                "Dirección de Pregrado · División de Vinculación Temprana",
                header_sub_style,
            )
        )
        story.append(Spacer(1, 0.3 * cm))
        story.append(
            HRFlowable(
                width="100%",
                thickness=1.5,
                color=cls._UFRO_NAVY,
                spaceBefore=2,
                spaceAfter=8,
            )
        )

        # 2. Folio de autenticidad
        story.append(Paragraph(f"Folio de Autenticidad: {payload.folio}", folio_style))
        story.append(Spacer(1, 0.4 * cm))

        # 3. Título de la Constancia
        story.append(
            Paragraph(
                "CONSTANCIA DE PARTICIPACIÓN LABORANTE",
                title_style,
            )
        )

        # 4. Cuerpo principal con datos del estudiante y resumen de horas
        issued_date_str = format_full_date_es(payload.issued_at)
        body_text = (
            f"La División de Vinculación Temprana de la Universidad de La Frontera "
            f"certifica que el(la) estudiante <b>{payload.student_full_name}</b>, "
            f"RUT <b>{payload.student_rut}</b>, N° de matrícula "
            f"<b>{payload.student_enrollment_number}</b>, perteneciente a la carrera de "
            f"<b>{payload.degree_name}</b>, ha participado activamente en calidad de "
            f"Laborante en actividades de vinculación temprana con asistencia debidamente "
            f"validada, acreditando un total de <b>{payload.total_hours:.2f} horas</b> "
            f"distribuidas en <b>{payload.total_activities}</b> actividad(es) institucional(es)."
        )
        story.append(Paragraph(body_text, body_style))

        # 5. Tabla de resumen de actividades validadas
        if payload.activities:
            story.append(
                Paragraph("Detalle de Actividades Acreditadas:", section_style)
            )
            table_data = [["Fecha", "Tipo de Actividad", "Horas Validadas"]]
            for act in payload.activities:
                table_data.append(
                    [
                        act.activity_date,
                        act.activity_type.replace("_", " ").capitalize(),
                        f"{act.duration_hours:.2f} hrs",
                    ]
                )
            table_data.append(
                [
                    "TOTAL ACREDITADO",
                    f"{payload.total_activities} actividad(es)",
                    f"{payload.total_hours:.2f} hrs",
                ]
            )

            table = Table(
                table_data,
                colWidths=[4.5 * cm, 7.5 * cm, 4.0 * cm],
                hAlign="CENTER",
            )
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), cls._UFRO_ACCENT),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTSIZE", (0, 0), (-1, 0), 10),
                        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
                        ("FONTNAME", (0, 1), (-1, -2), "Helvetica"),
                        ("FONTSIZE", (0, 1), (-1, -2), 9.5),
                        ("ALIGN", (0, 1), (0, -1), "CENTER"),
                        ("ALIGN", (1, 1), (1, -1), "LEFT"),
                        ("ALIGN", (2, 1), (2, -1), "RIGHT"),
                        ("BACKGROUND", (0, -1), (-1, -1), cls._BG_LIGHT),
                        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                        ("TEXTCOLOR", (0, -1), (-1, -1), cls._UFRO_NAVY),
                        ("GRID", (0, 0), (-1, -1), 0.5, cls._BORDER_GRAY),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ]
                )
            )
            story.append(table)
            story.append(Spacer(1, 0.6 * cm))

        # 6. Cierre formal y fecha de emisión
        closing_text = (
            f"Se extiende la presente constancia a petición del(de la) interesado(a) "
            f"para los fines que estime convenientes, en la ciudad de Temuco, "
            f"el {issued_date_str}."
        )
        story.append(Paragraph(closing_text, body_style))
        story.append(Spacer(1, 1.5 * cm))

        # 7. Pie de firma y código de verificación
        story.append(
            HRFlowable(
                width="45%",
                thickness=0.8,
                color=cls._UFRO_NAVY,
                spaceBefore=4,
                spaceAfter=4,
            )
        )
        story.append(
            Paragraph(
                "<b>División de Vinculación Temprana</b><br/>Universidad de La Frontera",
                header_sub_style,
            )
        )
        story.append(Spacer(1, 0.8 * cm))
        story.append(
            Paragraph(
                f"Documento generado electrónicamente · Folio de verificación: {payload.folio}",
                footer_style,
            )
        )

        doc.build(story)
        buffer.seek(0)
        return buffer
