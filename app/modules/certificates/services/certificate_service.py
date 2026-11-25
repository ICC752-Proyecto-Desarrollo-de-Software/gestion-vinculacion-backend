"""Servicio de lógica de negocio para la validación, emisión y descarga de constancias (RF-15, RN-05)."""

import io
import secrets
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.repositories import auth_repository
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import Activity
from app.modules.certificates.models.certificate_model import Certificate
from app.modules.certificates.repositories import certificate_repository
from app.modules.certificates.schemas.certificate_schema import (
    CertificateActivitySnapshotItem,
    CertificateResponse,
    CoordinatorCertificateItemResponse,
)
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.modules.student_staff.repositories import student_staff_repository
from app.shared.document_generation.excel_service import format_short_date
from app.shared.document_generation.pdf_service import (
    CertificateActivityItem,
    CertificatePdfPayload,
    PdfGenerator,
)
from app.shared.time_utils import SANTIAGO_TZ


class CertificateService:
    """Gestiona la emisión, consulta y renderizado en memoria de constancias de vinculación."""

    def __init__(self, db: AsyncSession) -> None:
        self.session = db

    @staticmethod
    def _compute_activity_hours(activity: Activity) -> float:
        """Calcula la duración en horas de una actividad redondeada a 2 decimales."""
        seconds = (
            activity.activity_end_datetime - activity.activity_start_datetime
        ).total_seconds()
        return round(max(seconds, 0.0) / 3600.0, 2)

    @staticmethod
    def _generate_folio(issued_at: datetime) -> str:
        """Genera un folio institucional único con año y token alfanumérico en mayúsculas."""
        year = issued_at.astimezone(SANTIAGO_TZ).year
        token = secrets.token_hex(4).upper()
        return f"UFRO-DVT-{year}-{token}"

    @staticmethod
    def _to_certificate_response(cert: Certificate) -> CertificateResponse:
        """Transforma una entidad ORM Certificate en su esquema de respuesta Pydantic."""
        snapshot_items = [
            CertificateActivitySnapshotItem(**item)
            for item in (cert.cert_activities_snapshot or [])
        ]
        return CertificateResponse(
            id_certificate=cert.id_certificate,
            folio=cert.cert_folio,
            id_staff=cert.cert_id_staff,
            total_hours=cert.cert_total_hours,
            total_activities=cert.cert_total_activities,
            issued_at=cert.cert_issued_at,
            activities=snapshot_items,
        )

    async def _get_approved_staff_or_fail(self, email: str) -> StudentStaff:
        """Obtiene el perfil de laborante aprobado con sus relaciones o lanza HTTPException 403."""
        staff = await student_staff_repository.get_staff_by_email(self.session, email)
        if not staff or staff.staff_status != StaffStatus.APPROVED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Acceso denegado: El usuario no cuenta con un perfil de laborante aprobado.",
            )
        return staff

    async def generate_certificate(
        self,
        firebase_user: FirebaseUserSchema,
    ) -> CertificateResponse:
        """Valida las participaciones aprobadas del laborante y emite una nueva constancia oficial.

        Raises:
            HTTPException: 403 si no tiene perfil aprobado; 400 si no registra actividades u horas validadas.
        """
        staff = await self._get_approved_staff_or_fail(firebase_user.email)

        validated_activities = (
            await certificate_repository.get_all_validated_activities_for_staff(
                self.session, staff.id_staff
            )
        )

        if not validated_activities:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No es posible emitir la constancia: no registras actividades con asistencia validada.",
            )

        snapshot: list[dict] = []
        total_hours = 0.0

        for act in validated_activities:
            hours = self._compute_activity_hours(act)
            if hours <= 0:
                continue
            total_hours = round(total_hours + hours, 2)
            act_type = (
                act.activity_type.value
                if hasattr(act.activity_type, "value")
                else str(act.activity_type)
            )
            snapshot.append(
                {
                    "activity_id": act.id_activity,
                    "activity_date": format_short_date(act.activity_start_datetime),
                    "activity_type": act_type,
                    "duration_hours": hours,
                }
            )

        if total_hours <= 0 or not snapshot:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No es posible emitir la constancia: el total de horas acreditadas es 0.",
            )

        now_santiago = datetime.now(SANTIAGO_TZ)
        folio = self._generate_folio(now_santiago)

        certificate = Certificate(
            cert_folio=folio,
            cert_id_staff=staff.id_staff,
            cert_total_hours=total_hours,
            cert_total_activities=len(snapshot),
            cert_activities_snapshot=snapshot,
            cert_issued_at=now_santiago,
        )

        created = await certificate_repository.create_certificate(
            self.session, certificate
        )
        await self.session.commit()
        return self._to_certificate_response(created)

    async def list_my_certificates(
        self,
        firebase_user: FirebaseUserSchema,
    ) -> list[CertificateResponse]:
        """Retorna el historial de constancias emitidas exclusivamente para el laborante autenticado (RN-05)."""
        staff = await self._get_approved_staff_or_fail(firebase_user.email)
        certificates = await certificate_repository.list_certificates_by_staff(
            self.session, staff.id_staff
        )
        return [self._to_certificate_response(c) for c in certificates]

    async def list_all_certificates_for_coordinator(
        self,
    ) -> list[CoordinatorCertificateItemResponse]:
        """Retorna el catálogo histórico de constancias emitidas para supervisión de coordinación."""
        certificates = await certificate_repository.list_all_certificates(self.session)
        items: list[CoordinatorCertificateItemResponse] = []

        for cert in certificates:
            staff = cert.student_staff
            user = staff.user if staff else None
            full_name = (
                f"{user.user_name} {user.user_lastname}".strip()
                if user
                else "Sin nombre"
            )
            degree_name = (
                staff.degree.degree_name if staff and staff.degree else "Sin carrera"
            )
            items.append(
                CoordinatorCertificateItemResponse(
                    id_certificate=cert.id_certificate,
                    folio=cert.cert_folio,
                    id_staff=cert.cert_id_staff,
                    staff_name=full_name,
                    staff_rut=staff.staff_rut if staff else "",
                    enrollment_number=staff.staff_enrollment_number if staff else "",
                    degree_name=degree_name,
                    total_hours=cert.cert_total_hours,
                    total_activities=cert.cert_total_activities,
                    issued_at=cert.cert_issued_at,
                )
            )
        return items

    async def download_certificate_pdf(
        self,
        certificate_id: int,
        firebase_user: FirebaseUserSchema,
    ) -> tuple[io.BytesIO, str]:
        """Compila en memoria el PDF de una constancia verificando privacidad estricta (RN-05).

        Permite la descarga únicamente al laborante titular del certificado o a un coordinador.
        """
        db_user = await auth_repository.get_user_by_email(
            self.session, firebase_user.email
        )
        if not db_user:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Acceso denegado: El usuario no se encuentra registrado en el sistema.",
            )

        role_type = db_user.role.role_type if db_user.role else None
        is_coordinator = (
            role_type in ("coordinador", "coordinacion")
            or db_user.coordinator is not None
        )

        cert = await certificate_repository.get_certificate_by_id(
            self.session, certificate_id
        )
        if not cert:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La constancia solicitada no existe.",
            )

        if not is_coordinator:
            if role_type != "laborante":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Acceso denegado: no tiene permisos para descargar constancias.",
                )
            staff = await self._get_approved_staff_or_fail(firebase_user.email)
            if cert.cert_id_staff != staff.id_staff:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Acceso denegado (RN-05): solo puedes descargar tus propias constancias.",
                )

        staff_owner = cert.student_staff
        user_owner = staff_owner.user if staff_owner else None
        full_name = (
            f"{user_owner.user_name} {user_owner.user_lastname}".strip()
            if user_owner
            else "Estudiante"
        )
        degree_name = (
            staff_owner.degree.degree_name
            if staff_owner and staff_owner.degree
            else "Sin carrera"
        )

        activity_items = [
            CertificateActivityItem(
                activity_date=item.get("activity_date", ""),
                activity_type=item.get("activity_type", ""),
                duration_hours=float(item.get("duration_hours", 0.0)),
            )
            for item in (cert.cert_activities_snapshot or [])
        ]

        payload = CertificatePdfPayload(
            folio=cert.cert_folio,
            issued_at=cert.cert_issued_at,
            student_full_name=full_name,
            student_rut=staff_owner.staff_rut if staff_owner else "",
            student_enrollment_number=(
                staff_owner.staff_enrollment_number if staff_owner else ""
            ),
            degree_name=degree_name,
            total_hours=cert.cert_total_hours,
            total_activities=cert.cert_total_activities,
            activities=activity_items,
        )

        pdf_buffer = PdfGenerator.generate_work_certificate(payload)
        filename = f"Constancia_{cert.cert_folio}.pdf"
        return pdf_buffer, filename
