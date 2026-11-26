"""Repositorio de acceso a datos para el módulo application_call.

Contiene exclusivamente operaciones sobre los modelos de SQLAlchemy.
No contiene lógica de negocio ni dependencias de capas superiores.
El commit/rollback lo controla el servicio.
"""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.models.coordinator_model import Coordinator
from app.auth.models.user_model import User
from app.modules.activities.models.activity_model import Activity, ActivityStatus
from app.modules.application_call.models.activity_invitation_model import (
    ActivityInvitation,
    InvitationStatus,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.application_call.models.application_call_degree_model import (
    ApplicationCallDegree,
)
from app.modules.application_call.models.application_call_model import (
    ApplicationCall,
    CallStatus,
)
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
    CallApplication,
)
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)

# --------------------------------------------------------------------------
# Convocatorias
# --------------------------------------------------------------------------


async def get_call_by_id(session: AsyncSession, call_id: int) -> ApplicationCall | None:
    """Obtiene una convocatoria por su ID cargando sus carreras destinatarias.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call_id (int): Identificador de la convocatoria.

    Returns:
        ApplicationCall | None: Instancia con carreras cargadas o None si no existe.
    """
    stmt = (
        select(ApplicationCall)
        .options(
            selectinload(ApplicationCall.degrees).selectinload(
                ApplicationCallDegree.degree
            )
        )
        .where(ApplicationCall.id_call == call_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def list_calls(session: AsyncSession) -> list[ApplicationCall]:
    """Lista todas las convocatorias ordenadas por fecha de creación.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.

    Returns:
        list[ApplicationCall]: Convocatorias con sus carreras destinatarias cargadas.
    """
    stmt = (
        select(ApplicationCall)
        .options(
            selectinload(ApplicationCall.degrees).selectinload(
                ApplicationCallDegree.degree
            )
        )
        .order_by(ApplicationCall.call_created_at.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_available_calls(
    session: AsyncSession,
    staff_id: int,
    degree_id: int,
) -> list[tuple[ApplicationCall, CallApplication | None]]:
    """Lista las convocatorias abiertas visibles para un laborante.

    Aplica las condiciones del flujo: la convocatoria está abierta, su
    actividad no está cancelada ni finalizada y la carrera del laborante está
    habilitada (o la convocatoria no restringe carreras). Incluye la
    postulación del laborante, si ya respondió.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        staff_id (int): Identificador del laborante autenticado.
        degree_id (int): Identificador de la carrera del laborante.

    Returns:
        list[tuple[ApplicationCall, CallApplication | None]]: Convocatorias con
            la postulación del laborante (None si aún no responde), ordenadas
            por fecha de inicio de la actividad.
    """
    has_degree_filter = exists().where(
        ApplicationCallDegree.call_degree_id_call == ApplicationCall.id_call
    )
    matches_degree = exists().where(
        and_(
            ApplicationCallDegree.call_degree_id_call == ApplicationCall.id_call,
            ApplicationCallDegree.call_degree_id_degree == degree_id,
        )
    )
    stmt = (
        select(ApplicationCall, CallApplication)
        .join(Activity, Activity.id_activity == ApplicationCall.call_id_activity)
        .outerjoin(
            CallApplication,
            and_(
                CallApplication.application_id_call == ApplicationCall.id_call,
                CallApplication.application_id_staff == staff_id,
            ),
        )
        .options(
            selectinload(ApplicationCall.degrees).selectinload(
                ApplicationCallDegree.degree
            )
        )
        .where(
            ApplicationCall.call_status == CallStatus.OPEN,
            Activity.activity_status.notin_(
                (ActivityStatus.CANCELLED, ActivityStatus.FINISHED)
            ),
            or_(~has_degree_filter, matches_degree),
        )
        .order_by(Activity.activity_start_datetime.asc())
    )
    result = await session.execute(stmt)
    return [(call, application) for call, application in result.all()]


async def get_activity_windows_by_ids(
    session: AsyncSession, activity_ids: Sequence[str]
) -> dict[str, Activity]:
    """Obtiene en una sola consulta las actividades vinculadas a unas convocatorias."""
    if not activity_ids:
        return {}

    stmt = select(Activity).where(Activity.id_activity.in_(set(activity_ids)))
    result = await session.execute(stmt)
    activities = result.scalars().all()
    return {activity.id_activity: activity for activity in activities}


async def create_call(session: AsyncSession, activity_id: str) -> ApplicationCall:
    """Crea una convocatoria para una actividad (estado por defecto: abierta).

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad convocada.

    Returns:
        ApplicationCall: Convocatoria creada (sin confirmar en BD).
    """
    call = ApplicationCall(call_id_activity=activity_id)
    session.add(call)
    await session.flush()
    return call


async def create_call_degree(
    session: AsyncSession, call_id: int, degree_id: int
) -> ApplicationCallDegree:
    """Registra una carrera destinataria de una convocatoria.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call_id (int): Identificador de la convocatoria.
        degree_id (int): Identificador de la carrera habilitada.

    Returns:
        ApplicationCallDegree: Fila de la relación N:N (sin confirmar en BD).
    """
    call_degree = ApplicationCallDegree(
        call_degree_id_call=call_id,
        call_degree_id_degree=degree_id,
    )
    session.add(call_degree)
    await session.flush()
    return call_degree


async def list_degree_ids_by_call(session: AsyncSession, call_id: int) -> list[int]:
    """Lista los IDs de las carreras destinatarias de una convocatoria.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call_id (int): Identificador de la convocatoria.

    Returns:
        list[int]: IDs de las carreras; vacío si la convocatoria es para todas.
    """
    stmt = select(ApplicationCallDegree.call_degree_id_degree).where(
        ApplicationCallDegree.call_degree_id_call == call_id
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def update_call_status(
    session: AsyncSession, call: ApplicationCall, new_status: CallStatus
) -> ApplicationCall:
    """Actualiza el estado de una convocatoria (abierta → cerrada).

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call (ApplicationCall): Convocatoria a actualizar.
        new_status (CallStatus): Nuevo estado.

    Returns:
        ApplicationCall: Instancia actualizada (sin confirmar en BD).
    """
    call.call_status = new_status
    await session.flush()
    return call


# --------------------------------------------------------------------------
# Validaciones de foráneas
# --------------------------------------------------------------------------


async def get_activity_by_id(
    session: AsyncSession, activity_id: str
) -> Activity | None:
    """Obtiene una actividad por su ID (String(1024), id de Google Calendar).

    Carga el coordinador con su usuario para armar los correos de notificación.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad.

    Returns:
        Activity | None: Actividad encontrada o None si no existe.
    """
    stmt = (
        select(Activity)
        .options(selectinload(Activity.coordinator).selectinload(Coordinator.user))
        .where(Activity.id_activity == activity_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_degrees_by_ids(
    session: AsyncSession, degree_ids: list[int]
) -> list[Degree]:
    """Obtiene las carreras que existen de una lista de IDs.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        degree_ids (list[int]): IDs de carreras a validar.

    Returns:
        list[Degree]: Carreras encontradas (las inexistentes se omiten).
    """
    stmt = select(Degree).where(Degree.id_degree.in_(degree_ids))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_faculties_by_ids(
    session: AsyncSession, faculty_ids: list[int]
) -> list[Faculty]:
    """Obtiene las facultades que existen de una lista de IDs.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        faculty_ids (list[int]): Identificadores de facultades a validar.

    Returns:
        list[Faculty]: Facultades encontradas (las inexistentes se omiten).
    """
    if not faculty_ids:
        return []
    stmt = select(Faculty).where(Faculty.id_faculty.in_(faculty_ids))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_degrees_by_faculty_ids(
    session: AsyncSession, faculty_ids: list[int]
) -> list[Degree]:
    """Obtiene todas las carreras pertenecientes a las facultades indicadas.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        faculty_ids (list[int]): Identificadores de facultades.

    Returns:
        list[Degree]: Carreras encontradas en esas facultades.
    """
    if not faculty_ids:
        return []
    stmt = select(Degree).where(Degree.degree_id_faculty.in_(faculty_ids))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_eligible_staff_by_degree_ids(
    session: AsyncSession, degree_ids: list[int] | None
) -> list[StudentStaff]:
    """Obtiene laborantes aprobados elegibles según las carreras convocadas.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        degree_ids (list[int] | None): Carreras destinatarias. Si es None o
            vacío, retorna todos los laborantes aprobados.

    Returns:
        list[StudentStaff]: Laborantes aprobados con usuario, carrera y facultad cargados.
    """
    stmt = (
        select(StudentStaff)
        .options(
            selectinload(StudentStaff.user),
            selectinload(StudentStaff.degree).selectinload(Degree.faculty),
        )
        .where(StudentStaff.staff_status == StaffStatus.APPROVED)
    )
    if degree_ids:
        stmt = stmt.where(StudentStaff.staff_id_degree.in_(degree_ids))
    result = await session.execute(stmt)
    return list(result.scalars().all())


# --------------------------------------------------------------------------
# Laborante (resolución por email)
# --------------------------------------------------------------------------


async def get_staff_by_email(session: AsyncSession, email: str) -> StudentStaff | None:
    """Obtiene el perfil de laborante a través del correo institucional del usuario.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        email (str): Correo del laborante.

    Returns:
        StudentStaff | None: Instancia del laborante o None si no existe.
    """
    stmt = (
        select(StudentStaff)
        .join(StudentStaff.user)
        .options(
            selectinload(StudentStaff.degree),
            selectinload(StudentStaff.user),
        )
        .where(User.user_email == email)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_staff_by_id(session: AsyncSession, staff_id: int) -> StudentStaff | None:
    """Obtiene el perfil de laborante por su ID con datos de usuario y carrera."""
    stmt = (
        select(StudentStaff)
        .options(
            selectinload(StudentStaff.user),
            selectinload(StudentStaff.degree).selectinload(Degree.faculty),
        )
        .where(StudentStaff.id_staff == staff_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_staff_by_ids(
    session: AsyncSession, staff_ids: list[int]
) -> list[StudentStaff]:
    """Obtiene los perfiles de laborante que existan para una lista de IDs.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        staff_ids (list[int]): Identificadores de laborantes a buscar.

    Returns:
        list[StudentStaff]: Laborantes encontrados con usuario, carrera y facultad
            cargados. Los IDs inexistentes se omiten.
    """
    if not staff_ids:
        return []
    stmt = (
        select(StudentStaff)
        .options(
            selectinload(StudentStaff.user),
            selectinload(StudentStaff.degree).selectinload(Degree.faculty),
        )
        .where(StudentStaff.id_staff.in_(staff_ids))
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def search_staff_for_assignment(
    session: AsyncSession,
    q: str | None = None,
    degree_id: int | None = None,
    faculty_id: int | None = None,
) -> list[StudentStaff]:
    """Lista laborantes aprobados para asignación directa con filtros opcionales."""
    stmt = (
        select(StudentStaff)
        .join(StudentStaff.user)
        .join(StudentStaff.degree)
        .outerjoin(Degree.faculty)
        .options(
            selectinload(StudentStaff.user),
            selectinload(StudentStaff.degree).selectinload(Degree.faculty),
        )
        .where(StudentStaff.staff_status == StaffStatus.APPROVED)
    )
    if q:
        q_like = f"%{q}%"
        stmt = stmt.where(
            or_(
                User.user_name.ilike(q_like),
                User.user_lastname.ilike(q_like),
                User.user_email.ilike(q_like),
            )
        )
    if degree_id is not None:
        stmt = stmt.where(StudentStaff.staff_id_degree == degree_id)
    if faculty_id is not None:
        stmt = stmt.where(Degree.degree_id_faculty == faculty_id)
    stmt = stmt.order_by(User.user_name.asc(), User.user_lastname.asc())
    result = await session.execute(stmt)
    return list(result.scalars().all())


# --------------------------------------------------------------------------
# Postulaciones
# --------------------------------------------------------------------------


async def get_application_by_call_and_staff(
    session: AsyncSession, call_id: int, staff_id: int
) -> CallApplication | None:
    """Obtiene la postulación de un laborante en una convocatoria específica.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call_id (int): Identificador de la convocatoria.
        staff_id (int): Identificador del laborante.

    Returns:
        CallApplication | None: Postulación encontrada o None si no existe.
    """
    stmt = select(CallApplication).where(
        CallApplication.application_id_call == call_id,
        CallApplication.application_id_staff == staff_id,
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def create_application(
    session: AsyncSession,
    call_id: int,
    staff_id: int,
    status: ApplicationStatus,
) -> CallApplication:
    """Crea una postulación de un laborante a una convocatoria.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call_id (int): Identificador de la convocatoria.
        staff_id (int): Identificador del laborante.
        status (ApplicationStatus): Respuesta del laborante (aceptada o rechazada).

    Returns:
        CallApplication: Postulación creada (sin confirmar en BD).
    """
    application = CallApplication(
        application_id_call=call_id,
        application_id_staff=staff_id,
        application_status=status,
    )
    session.add(application)
    await session.flush()
    return application


async def refresh_application_response(
    session: AsyncSession,
    application: CallApplication,
    new_status: ApplicationStatus,
) -> CallApplication:
    """Actualiza la respuesta de un laborante y refresca su timestamp de llegada.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        application (CallApplication): Postulación a actualizar.
        new_status (ApplicationStatus): Nueva respuesta (aceptada o rechazada).

    Returns:
        CallApplication: Instancia actualizada (sin confirmar en BD).
    """
    application.application_status = new_status
    application.application_responded_at = func.now()
    await session.flush()
    return application


async def list_applications_by_call(
    session: AsyncSession, call_id: int
) -> list[CallApplication]:
    """Lista las postulaciones de una convocatoria con datos del laborante, ordenadas por llegada.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call_id (int): Identificador de la convocatoria.

    Returns:
        list[CallApplication]: Postulaciones ordenadas por application_responded_at ASC.
    """
    stmt = (
        select(CallApplication)
        .join(CallApplication.student_staff)
        .join(StudentStaff.user)
        .join(StudentStaff.degree)
        .options(
            selectinload(CallApplication.student_staff).selectinload(StudentStaff.user),
            selectinload(CallApplication.student_staff).selectinload(
                StudentStaff.degree
            ),
        )
        .where(CallApplication.application_id_call == call_id)
        .order_by(CallApplication.application_responded_at.asc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_application_by_id(
    session: AsyncSession, application_id: int
) -> CallApplication | None:
    """Obtiene una postulación por su ID con datos del laborante.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        application_id (int): Identificador de la postulación.

    Returns:
        CallApplication | None: Postulación encontrada o None si no existe.
    """
    stmt = (
        select(CallApplication)
        .join(CallApplication.student_staff)
        .join(StudentStaff.user)
        .join(StudentStaff.degree)
        .options(
            selectinload(CallApplication.student_staff).selectinload(StudentStaff.user),
            selectinload(CallApplication.student_staff).selectinload(
                StudentStaff.degree
            ),
        )
        .where(CallApplication.id_application == application_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def update_application_status(
    session: AsyncSession,
    application: CallApplication,
    new_status: ApplicationStatus,
) -> CallApplication:
    """Actualiza el estado de una postulación (transiciones del diagrama).

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        application (CallApplication): Postulación a actualizar.
        new_status (ApplicationStatus): Nuevo estado.

    Returns:
        CallApplication: Instancia actualizada (sin confirmar en BD).
    """
    application.application_status = new_status
    await session.flush()
    return application


async def count_applications_by_call(
    session: AsyncSession, call_id: int
) -> dict[str, int]:
    """Cuenta las postulaciones de una convocatoria agrupadas por estado.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call_id (int): Identificador de la convocatoria.

    Returns:
        dict[str, int]: Conteo por estado; las claves sin postulaciones no aparecen.
    """
    stmt = (
        select(
            CallApplication.application_status,
            func.count().label("total"),
        )
        .where(CallApplication.application_id_call == call_id)
        .group_by(CallApplication.application_status)
    )
    result = await session.execute(stmt)
    return {str(status.value): total for status, total in result.all()}


async def count_applications_by_calls(
    session: AsyncSession, call_ids: Sequence[int]
) -> dict[int, dict[str, int]]:
    """Cuenta las postulaciones de varias convocatorias agrupadas por estado.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        call_ids (Sequence[int]): Identificadores de las convocatorias a contar.

    Returns:
        dict[int, dict[str, int]]: Conteo por convocatoria y estado; las claves sin
            postulaciones no aparecen.
    """
    if not call_ids:
        return {}

    stmt = (
        select(
            CallApplication.application_id_call,
            CallApplication.application_status,
            func.count().label("total"),
        )
        .where(CallApplication.application_id_call.in_(set(call_ids)))
        .group_by(
            CallApplication.application_id_call,
            CallApplication.application_status,
        )
    )
    result = await session.execute(stmt)
    counts: dict[int, dict[str, int]] = {call_id: {} for call_id in call_ids}
    for call_id, status, total in result.all():
        counts.setdefault(call_id, {})[str(status.value)] = total
    return counts


# --------------------------------------------------------------------------
# Selección (activity_staff)
# --------------------------------------------------------------------------


async def create_activity_staff(
    session: AsyncSession, activity_id: str, staff_id: int
) -> ActivityStaff:
    """Registra a un laborante como participante de una actividad.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad (id Google Calendar).
        staff_id (int): Identificador del laborante seleccionado.

    Returns:
        ActivityStaff: Registro de participación creado (sin confirmar en BD).
    """
    participation = ActivityStaff(
        act_staff_id_activity=activity_id,
        act_staff_id_staff=staff_id,
    )
    session.add(participation)
    await session.flush()
    return participation


async def list_activity_staff_by_activity(
    session: AsyncSession, activity_id: str
) -> list[ActivityStaff]:
    """Lista los registros de participación de una actividad con laborante y usuario.

    No filtra por asistencia: esa decisión corresponde al servicio.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad (id Google Calendar).

    Returns:
        list[ActivityStaff]: Registros con `student_staff` y su `user` cargados.
    """
    stmt = (
        select(ActivityStaff)
        .where(ActivityStaff.act_staff_id_activity == activity_id)
        .options(
            selectinload(ActivityStaff.student_staff).selectinload(StudentStaff.user)
        )
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_activity_staff_by_staff(
    session: AsyncSession, staff_id: int
) -> list[tuple[ActivityStaff, CallStatus | None]]:
    """Lista las participaciones de un laborante con el estado de su convocatoria.

    Incluye las asignaciones directas (sin convocatoria), cuyo estado es None.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        staff_id (int): Identificador del laborante.

    Returns:
        list[tuple[ActivityStaff, CallStatus | None]]: Participaciones ordenadas
            por fecha de asignación descendente, junto con el estado de la
            convocatoria asociada (None si no existe).
    """
    stmt = (
        select(ActivityStaff, ApplicationCall.call_status)
        .outerjoin(
            ApplicationCall,
            ApplicationCall.call_id_activity == ActivityStaff.act_staff_id_activity,
        )
        .where(ActivityStaff.act_staff_id_staff == staff_id)
        .order_by(ActivityStaff.act_staff_assigned_at.desc())
    )
    result = await session.execute(stmt)
    return [(participation, call_status) for participation, call_status in result.all()]


async def get_invitation_by_id(
    session: AsyncSession, invitation_id: int
) -> ActivityInvitation | None:
    """Obtiene una invitación por su ID con actividad y laborante cargados.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        invitation_id (int): Identificador de la invitación.

    Returns:
        ActivityInvitation | None: Invitación encontrada o None si no existe.
    """
    stmt = (
        select(ActivityInvitation)
        .options(
            selectinload(ActivityInvitation.activity),
            selectinload(ActivityInvitation.student_staff).selectinload(
                StudentStaff.user
            ),
            selectinload(ActivityInvitation.student_staff).selectinload(
                StudentStaff.degree
            ),
        )
        .where(ActivityInvitation.id_invitation == invitation_id)
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def get_invitation_by_activity_and_staff(
    session: AsyncSession, activity_id: str, staff_id: int
) -> ActivityInvitation | None:
    """Obtiene la invitación de un laborante para una actividad.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad.
        staff_id (int): Identificador del laborante.

    Returns:
        ActivityInvitation | None: Invitación encontrada o None si no existe.
    """
    stmt = select(ActivityInvitation).where(
        ActivityInvitation.invitation_id_activity == activity_id,
        ActivityInvitation.invitation_id_staff == staff_id,
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def list_invitations_by_activity_and_staff_ids(
    session: AsyncSession, activity_id: str, staff_ids: list[int]
) -> list[ActivityInvitation]:
    """Obtiene las invitaciones de varios laborantes para una actividad.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad.
        staff_ids (list[int]): Identificadores de los laborantes a consultar.

    Returns:
        list[ActivityInvitation]: Invitaciones encontradas. Los laborantes sin
            invitación se omiten.
    """
    if not staff_ids:
        return []
    stmt = select(ActivityInvitation).where(
        ActivityInvitation.invitation_id_activity == activity_id,
        ActivityInvitation.invitation_id_staff.in_(staff_ids),
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_invitations_by_staff(
    session: AsyncSession, staff_id: int
) -> list[ActivityInvitation]:
    """Lista las invitaciones de un laborante con su actividad asociada.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        staff_id (int): Identificador del laborante.

    Returns:
        list[ActivityInvitation]: Invitaciones ordenadas por envío descendente y,
            ante empate, por ID descendente.
    """
    stmt = (
        select(ActivityInvitation)
        .options(
            selectinload(ActivityInvitation.activity),
            selectinload(ActivityInvitation.student_staff).selectinload(
                StudentStaff.user
            ),
            selectinload(ActivityInvitation.student_staff).selectinload(
                StudentStaff.degree
            ),
        )
        .where(ActivityInvitation.invitation_id_staff == staff_id)
        .order_by(
            ActivityInvitation.invitation_sent_at.desc(),
            ActivityInvitation.id_invitation.desc(),
        )
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_invitations_by_activity(
    session: AsyncSession, activity_id: str
) -> list[ActivityInvitation]:
    """Lista las invitaciones de una actividad con sus laborantes cargados.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad.

    Returns:
        list[ActivityInvitation]: Invitaciones ordenadas por envío descendente y,
            ante empate, por ID descendente.
    """
    stmt = (
        select(ActivityInvitation)
        .options(
            selectinload(ActivityInvitation.activity),
            selectinload(ActivityInvitation.student_staff).selectinload(
                StudentStaff.user
            ),
            selectinload(ActivityInvitation.student_staff).selectinload(
                StudentStaff.degree
            ),
        )
        .where(ActivityInvitation.invitation_id_activity == activity_id)
        .order_by(
            ActivityInvitation.invitation_sent_at.desc(),
            ActivityInvitation.id_invitation.desc(),
        )
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def create_invitation(
    session: AsyncSession, activity_id: str, staff_id: int
) -> ActivityInvitation:
    """Registra una invitación directa pendiente.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad.
        staff_id (int): Identificador del laborante invitado.

    Returns:
        ActivityInvitation: Invitación creada sin confirmar en BD.
    """
    invitation = ActivityInvitation(
        invitation_id_activity=activity_id,
        invitation_id_staff=staff_id,
    )
    session.add(invitation)
    await session.flush()
    return invitation


async def update_invitation_response(
    session: AsyncSession,
    invitation: ActivityInvitation,
    new_status: InvitationStatus,
    responded_at: datetime,
) -> ActivityInvitation:
    """Actualiza el estado y la fecha de respuesta de una invitación.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        invitation (ActivityInvitation): Invitación a actualizar.
        new_status (InvitationStatus): Nuevo estado de la invitación.
        responded_at (datetime): Fecha y hora de la respuesta.

    Returns:
        ActivityInvitation: Invitación actualizada sin confirmar en BD.
    """
    invitation.invitation_status = new_status
    invitation.invitation_responded_at = responded_at
    await session.flush()
    return invitation


async def reset_invitation_for_resend(
    session: AsyncSession, invitation: ActivityInvitation, sent_at: datetime
) -> ActivityInvitation:
    """Reinicia una invitación para reenviarla al laborante.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        invitation (ActivityInvitation): Invitación a reiniciar.
        sent_at (datetime): Nueva fecha y hora de envío.

    Returns:
        ActivityInvitation: Invitación reiniciada sin confirmar en BD.
    """
    invitation.invitation_status = InvitationStatus.PENDING
    invitation.invitation_responded_at = None
    invitation.invitation_sent_at = sent_at
    await session.flush()
    return invitation


async def get_activity_staff_by_activity_and_staff(
    session: AsyncSession, activity_id: str, staff_id: int
) -> ActivityStaff | None:
    """Obtiene la participación de un laborante en una actividad.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad.
        staff_id (int): Identificador del laborante.

    Returns:
        ActivityStaff | None: Participación encontrada o None si no existe.
    """
    stmt = select(ActivityStaff).where(
        ActivityStaff.act_staff_id_activity == activity_id,
        ActivityStaff.act_staff_id_staff == staff_id,
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def list_activity_staff_by_activity_and_staff_ids(
    session: AsyncSession, activity_id: str, staff_ids: list[int]
) -> list[ActivityStaff]:
    """Obtiene las participaciones de varios laborantes en una actividad.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        activity_id (str): Identificador de la actividad.
        staff_ids (list[int]): Identificadores de los laborantes a consultar.

    Returns:
        list[ActivityStaff]: Participaciones encontradas, incluidas las marcadas
            como no asistidas. Los laborantes sin participación se omiten.
    """
    if not staff_ids:
        return []
    stmt = select(ActivityStaff).where(
        ActivityStaff.act_staff_id_activity == activity_id,
        ActivityStaff.act_staff_id_staff.in_(staff_ids),
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def reactivate_activity_staff(
    session: AsyncSession,
    participation: ActivityStaff,
    assigned_at: datetime,
) -> ActivityStaff:
    """Reactiva una participación previamente marcada como no asistida.

    Args:
        session (AsyncSession): Sesión asíncrona de base de datos.
        participation (ActivityStaff): Participación a reactivar.
        assigned_at (datetime): Nueva fecha y hora de asignación.

    Returns:
        ActivityStaff: Participación reactivada sin confirmar en BD.
    """
    participation.act_staff_attended = None
    participation.act_staff_attendance_at = None
    participation.act_staff_assigned_at = assigned_at
    await session.flush()
    return participation
