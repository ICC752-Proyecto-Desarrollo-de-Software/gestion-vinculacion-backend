"""Repositorio de acceso a datos para la emisión y consulta de constancias."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.modules.activities.models.activity_model import Activity, ActivityStatus
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.certificates.models.certificate_model import Certificate
from app.modules.student_staff.models.student_staff_model import StudentStaff


async def get_all_validated_activities_for_staff(
    session: AsyncSession,
    staff_id: int,
) -> list[Activity]:
    """Obtiene todas las actividades con asistencia aprobada (`act_staff_attended = True`) de un laborante.

    Excluye actividades canceladas y ordena cronológicamente por fecha de inicio.
    """
    stmt = (
        select(Activity)
        .join(
            ActivityStaff,
            ActivityStaff.act_staff_id_activity == Activity.id_activity,
        )
        .where(
            ActivityStaff.act_staff_id_staff == staff_id,
            ActivityStaff.act_staff_attended.is_(True),
            Activity.activity_status != ActivityStatus.CANCELLED,
        )
        .order_by(Activity.activity_start_datetime.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def create_certificate(
    session: AsyncSession,
    certificate: Certificate,
) -> Certificate:
    """Persiste un nuevo certificado en la base de datos y recarga sus relaciones."""
    session.add(certificate)
    await session.flush()
    await session.refresh(certificate)
    return certificate


async def get_certificate_by_id(
    session: AsyncSession,
    certificate_id: int,
) -> Certificate | None:
    """Obtiene un certificado por su ID con las relaciones de laborante, usuario y carrera cargadas."""
    stmt = (
        select(Certificate)
        .options(
            joinedload(Certificate.student_staff).joinedload(StudentStaff.user),
            joinedload(Certificate.student_staff).joinedload(StudentStaff.degree),
        )
        .where(Certificate.id_certificate == certificate_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def list_certificates_by_staff(
    session: AsyncSession,
    staff_id: int,
) -> list[Certificate]:
    """Lista el historial de certificados emitidos para un laborante específico (más recientes primero)."""
    stmt = (
        select(Certificate)
        .where(Certificate.cert_id_staff == staff_id)
        .order_by(Certificate.cert_issued_at.desc(), Certificate.id_certificate.desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_all_certificates(
    session: AsyncSession,
) -> list[Certificate]:
    """Lista el catálogo histórico de todos los certificados emitidos para supervisión de coordinación."""
    stmt = (
        select(Certificate)
        .options(
            joinedload(Certificate.student_staff).joinedload(StudentStaff.user),
            joinedload(Certificate.student_staff).joinedload(StudentStaff.degree),
        )
        .order_by(Certificate.cert_issued_at.desc(), Certificate.id_certificate.desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().unique().all())
