"""Servicio de lógica de negocio para el módulo application_call (convocatorias).

Implementa el flujo de postulación y selección de laborantes sobre la base de datos,
siguiendo el flujo aprobado (docs/flujo-convocatorias.html):

1. El coordinador abre una convocatoria para una actividad, opcionalmente
   restringiendo las carreras destinatarias (application_call_degrees).
2. Los laborantes habilitados postulan (aceptan o rechazan) y su respuesta
   se guarda en call_applications con la hora de llegada.
3. El coordinador consulta las postulaciones en orden de llegada y confirma
   la selección en una sola transacción: los elegidos pasan a "seleccionada"
   y se registran en activity_staff; el resto de las aceptadas pasa a
   "en_espera" y la convocatoria se cierra.

Reglas aplicadas en esta tarea (ver documentación del flujo):
- RN-01: choque de horario con class_blocks consultado vía ScheduleService.
- Cupos por convocatoria (RN-02/RF-12): fuera del modelo aprobado.

El commit/rollback lo controla este servicio: `get_db` no hace commit automático.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.services.activity_lookup_service import (
    ActivityLookupService,
)
from app.modules.application_call.models.application_call_model import (
    ApplicationCall,
    CallStatus,
)
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
    CallApplication,
)
from app.modules.application_call.repositories import (
    application_call_repository,
)
from app.modules.application_call.schemas.application_call_schema import (
    ActivityWindow,
    ApplicationCallCreate,
    ApplicationCallResponse,
    ApplicationStatusUpdate,
    AvailableCallResponse,
    CallApplicationCreate,
    CallApplicationResponse,
    CallCounts,
    ConfirmSelectionRequest,
    DirectAssignmentRequest,
    EligibleStaffResponse,
    MyActivityResponse,
    StaffForAssignmentResponse,
)
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.modules.student_staff.schemas.schedule_schema import (
    AvailabilityRangeItem,
    AvailabilityRangesCheckRequest,
)
from app.shared.calendar.services.calendar_service import CalendarService
from app.shared.notifications.schemas.notification_schema import (
    ActivityInfo,
    CallOpenedPayload,
    RecipientInfo,
    StaffAssignedPayload,
)
from app.shared.notifications.services.notification_service import (
    NotificationService,
)

if TYPE_CHECKING:
    from app.modules.activities.models.activity_model import Activity
    from app.modules.student_staff.schemas.schedule_schema import (
        OverlappingBlockInfo,
        StaffAvailabilityResult,
    )
    from app.modules.student_staff.services.schedule_service import ScheduleService


def _recipient_from_staff(staff: StudentStaff) -> RecipientInfo | None:
    """Convierte un laborante en destinatario de correo.

    Returns:
        RecipientInfo | None: None si el laborante no tiene usuario o correo.
    """
    user = staff.user
    if user is None or not user.user_email:
        return None
    name = f"{user.user_name} {user.user_lastname}".strip()
    return RecipientInfo(name=name, email=user.user_email)


def _is_activity_scheduled(activity: Activity) -> bool:
    """Indica si la actividad sigue programada y no ha terminado.

    Returns:
        bool: True si la actividad sigue programada y no ha terminado.
    """
    from app.modules.activities.models.activity_model import ActivityStatus

    return (
        activity.activity_status == ActivityStatus.SCHEDULED
        and datetime.now(UTC) < activity.activity_end_datetime
    )


class ApplicationCallService:
    """Servicio de negocio para la gestión de convocatorias y postulaciones."""

    def __init__(
        self,
        session: AsyncSession,
        calendar_service: CalendarService | None = None,
        notification_service: NotificationService | None = None,
        schedule_service: ScheduleService | None = None,
        activity_lookup_service: ActivityLookupService | None = None,
    ) -> None:
        self.session = session
        self.calendar_service = calendar_service
        self.notification_service = notification_service
        self.schedule_service = schedule_service
        self.activity_lookup_service = activity_lookup_service or ActivityLookupService(
            session
        )

    def _build_activity_info(self, activity: Activity) -> ActivityInfo:
        """Arma los datos planos de la actividad para los correos.

        Lee título, descripción y lugar desde Google Calendar; si falla o no hay
        servicio de Calendar, usa un título genérico y deja el resto vacío.
        """
        title = f"Actividad ({activity.activity_type.value})"
        description = ""
        location = ""
        if self.calendar_service is not None:
            try:
                event = self.calendar_service.get_event(activity.id_activity)
                title = event.summary or title
                description = event.description or ""
                location = event.location or ""
            except Exception as exc:  # noqa: BLE001  # Cualquier fallo de Calendar (DNS, token) usa el respaldo; el correo se envía igual
                logger.warning(
                    "No se pudo leer Calendar para notificar la actividad {}: {}",
                    activity.id_activity,
                    exc,
                )
        coordinator_user = (
            activity.coordinator.user
            if getattr(activity, "coordinator", None)
            else None
        )
        coordinator_name = None
        coordinator_email = None
        if coordinator_user is not None:
            name_val = getattr(coordinator_user, "user_name", None)
            last_val = getattr(coordinator_user, "user_lastname", None)
            if isinstance(name_val, str) and isinstance(last_val, str):
                coordinator_name = f"{name_val} {last_val}".strip()
            email_val = getattr(coordinator_user, "user_email", None)
            if isinstance(email_val, str):
                coordinator_email = email_val
        return ActivityInfo(
            title=title,
            activity_id=activity.id_activity,
            description=description,
            location=location,
            activity_type=activity.activity_type.value,
            start_datetime=activity.activity_start_datetime,
            end_datetime=activity.activity_end_datetime,
            hourly_payment=activity.activity_hourly_payment,
            coordinator_name=coordinator_name,
            coordinator_email=coordinator_email,
        )

    def _recipients_for_assignment(
        self, staff_list: list[StudentStaff]
    ) -> list[RecipientInfo]:
        """Convierte laborantes en destinatarios sin lanzar nunca.

        Devuelve lista vacía si no hay servicio de notificaciones; omite a los
        laborantes sin usuario o correo.
        """
        if self.notification_service is None:
            return []
        recipients: list[RecipientInfo] = []
        for staff in staff_list:
            try:
                recipient = _recipient_from_staff(staff)
            except Exception:  # noqa: BLE001  # Un destinatario inválido no debe romper la asignación
                logger.exception("No se pudo armar el destinatario de la asignación")
                continue
            if recipient is not None:
                recipients.append(recipient)
        return recipients

    async def _notify_staff_assigned(
        self,
        activity_id: str,
        recipients: list[RecipientInfo],
        via_call: bool,
        activity: Activity | None = None,
    ) -> None:
        """Encola el correo de asignación a una actividad programada.

        Nunca lanza: un fallo de notificación no debe afectar la respuesta.
        Si ya se cargó la actividad, se pasa en `activity` para no volver a leerla.
        """
        if self.notification_service is None or not recipients:
            return
        try:
            if activity is None:
                activity = await application_call_repository.get_activity_by_id(
                    self.session, activity_id
                )
            if activity is None or not _is_activity_scheduled(activity):
                return
            payload = StaffAssignedPayload(
                activity=self._build_activity_info(activity), via_call=via_call
            )
            self.notification_service.notify_staff_assigned(recipients, payload)
        except Exception:  # noqa: BLE001  # Un fallo de notificación nunca debe romper la asignación
            logger.exception(
                "No se pudo notificar la asignación a la actividad {}", activity_id
            )

    def _build_activity_window(self, activity: Activity) -> ActivityWindow:
        """Convierte una actividad en la ventana de fechas usada por disponibilidad."""
        return ActivityWindow(
            activity_id=activity.id_activity,
            start_datetime=activity.activity_start_datetime,
            end_datetime=activity.activity_end_datetime,
        )

    async def _check_availability_for_windows(
        self,
        windows: Sequence[ActivityWindow],
        staff_ids: Sequence[int],
    ) -> dict[str, dict[int, StaffAvailabilityResult]]:
        """Consulta en un solo lote los traslapes para varias ventanas y laborantes.

        Si no se inyectó `ScheduleService`, no aplica filtro y devuelve un mapa vacío.
        """
        if not windows or not staff_ids or self.schedule_service is None:
            return {}

        payload = AvailabilityRangesCheckRequest(
            staff_ids=sorted(set(staff_ids)),
            ranges=[
                AvailabilityRangeItem(
                    range_id=window.activity_id,
                    start_datetime=window.start_datetime,
                    end_datetime=window.end_datetime,
                )
                for window in windows
            ],
        )

        try:
            response = await self.schedule_service.check_availability_for_ranges(
                payload
            )
        except Exception as exc:
            logger.exception(
                "No se pudo verificar la disponibilidad de {} ventana(s)",
                len(windows),
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="No se pudo verificar la disponibilidad horaria.",
            ) from exc

        return {
            range_id: {result.id_staff: result for result in results}
            for range_id, results in response.results.items()
        }

    async def _check_activity_availability(
        self, activity: Activity, staff_ids: Sequence[int]
    ) -> dict[int, StaffAvailabilityResult]:
        """Consulta la disponibilidad de una actividad para los laborantes dados."""
        if self.schedule_service is None or not staff_ids:
            return {}

        window = self._build_activity_window(activity)
        results_by_window = await self._check_availability_for_windows(
            [window], staff_ids
        )
        return results_by_window.get(window.activity_id, {})

    @staticmethod
    def _busy_staff_ids(results: dict[int, StaffAvailabilityResult]) -> set[int]:
        """Extrae los IDs de laborantes que presentan traslape."""
        return {id_staff for id_staff, result in results.items() if result.is_busy}

    @staticmethod
    def _format_conflict_detail(blocks: Sequence[OverlappingBlockInfo]) -> str:
        """Construye el detalle legible de los bloques que generan traslape."""
        descriptions = [
            f"{block.block_subject_name} ({block.block_subject_code}), "
            f"día {block.block_weekday} "
            f"{block.block_start_time.strftime('%H:%M')}-"
            f"{block.block_end_time.strftime('%H:%M')}"
            for block in blocks
        ]
        return (
            "El horario del laborante choca con la actividad: "
            + "; ".join(descriptions)
            + "."
        )

    async def _load_eligible_staff(self, degree_ids: list[int]) -> list[StudentStaff]:
        """Obtiene la nómina elegible tolerando la ausencia del helper opcional."""
        get_eligible = getattr(
            application_call_repository, "get_eligible_staff_by_degree_ids", None
        )
        if not callable(get_eligible):
            return []
        try:
            maybe_eligible = get_eligible(self.session, degree_ids or None)
            if hasattr(maybe_eligible, "__await__"):
                return await maybe_eligible
            return list(maybe_eligible or [])
        except Exception as exc:  # noqa: BLE001  # Enriquecimiento opcional: no bloquea la convocatoria
            logger.debug("No se pudo calcular la nómina de elegibles: {}", exc)
            return []

    async def _exclude_staff_with_schedule_conflict(
        self, activity: Activity, staff: Sequence[StudentStaff]
    ) -> list[StudentStaff]:
        """Descarta laborantes cuyo horario choca con la ventana de la actividad."""
        staff_ids = [
            member.id_staff
            for member in staff
            if getattr(member, "id_staff", None) is not None
        ]
        results = await self._check_activity_availability(activity, staff_ids)
        busy_ids = self._busy_staff_ids(results)
        return [
            member
            for member in staff
            if getattr(member, "id_staff", None) not in busy_ids
        ]

    async def _load_activity_windows_by_call(
        self, rows: Sequence[tuple[ApplicationCall, CallApplication | None]]
    ) -> list[ActivityWindow]:
        """Construye las ventanas de actividad de las convocatorias listadas."""
        if self.schedule_service is None:
            return []

        activity_ids = [call.call_id_activity for call, _ in rows]
        unique_ids = sorted(set(activity_ids))
        if not unique_ids:
            return []

        try:
            activities = await self.activity_lookup_service.get_activity_windows_by_ids(
                unique_ids
            )
        except Exception as exc:  # noqa: BLE001  # Sin fechas no se aplica el filtro horario
            logger.debug(
                "No se pudieron cargar las actividades de las convocatorias: {}", exc
            )
            return []
        if not isinstance(activities, dict):
            return []

        windows: list[ActivityWindow] = []
        for activity_id in unique_ids:
            activity = activities.get(activity_id)
            if activity is None:
                continue
            start = getattr(activity, "activity_start_datetime", None)
            end = getattr(activity, "activity_end_datetime", None)
            if not isinstance(start, datetime) or not isinstance(end, datetime):
                continue
            windows.append(
                ActivityWindow(
                    activity_id=activity_id,
                    start_datetime=start,
                    end_datetime=end,
                )
            )
        return windows

    # --------------------------------------------------------------------------
    # Métodos privados de mapeo (DTO builders)
    # --------------------------------------------------------------------------

    def _build_call_response(self, call: ApplicationCall) -> ApplicationCallResponse:
        """Construye el DTO ApplicationCallResponse con sus carreras y conteos por estado.

        Args:
            call (ApplicationCall): Convocatoria con relación `degrees` cargada.

        Returns:
            ApplicationCallResponse: DTO listo para la respuesta.
        """
        degree_ids = [cd.call_degree_id_degree for cd in call.degrees]
        return ApplicationCallResponse(
            id_call=call.id_call,
            activity_id=call.call_id_activity,
            call_status=call.call_status,
            call_created_at=call.call_created_at,
            degree_ids=degree_ids,
            counts=CallCounts(aceptada=0, rechazada=0, seleccionada=0, en_espera=0),
        )

    def _build_application_response(
        self, application: CallApplication
    ) -> CallApplicationResponse:
        """Construye el DTO CallApplicationResponse con los datos del laborante.

        Args:
            application (CallApplication): Postulación con `student_staff.user`
                y `student_staff.degree` cargados.

        Returns:
            CallApplicationResponse: DTO listo para la respuesta.
        """
        staff = application.student_staff
        user = staff.user if staff else None
        staff_name = ""
        if user:
            staff_name = f"{user.user_name or ''} {user.user_lastname or ''}".strip()
        return CallApplicationResponse(
            id_application=application.id_application,
            id_call=application.application_id_call,
            staff_id=application.application_id_staff,
            status=application.application_status,
            responded_at=application.application_responded_at,
            staff_name=staff_name or "Desconocido",
            staff_email=user.user_email if user else "desconocido@ufro.cl",
            degree_name=staff.degree.degree_name if staff and staff.degree else None,
        )

    @staticmethod
    def _counts_from_raw(raw: dict[str, int]) -> CallCounts:
        """Convierte un conteo crudo por estado en CallCounts."""
        return CallCounts(
            aceptada=raw.get("aceptada", 0),
            rechazada=raw.get("rechazada", 0),
            seleccionada=raw.get("seleccionada", 0),
            en_espera=raw.get("en_espera", 0),
        )

    async def _get_counts(self, call_id: int) -> CallCounts:
        """Obtiene los conteos de postulaciones de una convocatoria por estado.

        Args:
            call_id (int): Identificador de la convocatoria.

        Returns:
            CallCounts: Conteo por cada estado; los estados sin postulaciones quedan en 0.
        """
        raw = await application_call_repository.count_applications_by_call(
            self.session, call_id
        )
        return self._counts_from_raw(raw)

    # --------------------------------------------------------------------------
    # Métodos privados de obtención y validación
    # --------------------------------------------------------------------------

    async def _get_call_or_404(self, call_id: int) -> ApplicationCall:
        """Obtiene una convocatoria por su ID o lanza 404 si no existe."""
        call = await application_call_repository.get_call_by_id(self.session, call_id)
        if not call:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No se encontró la convocatoria con id {call_id}.",
            )
        return call

    async def _get_application_or_404(self, application_id: int) -> CallApplication:
        """Obtiene una postulación por su ID o lanza 404 si no existe."""
        application = await application_call_repository.get_application_by_id(
            self.session, application_id
        )
        if not application:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No se encontró la postulación con id {application_id}.",
            )
        return application

    async def _resolve_staff_or_403(
        self, firebase_user: FirebaseUserSchema
    ) -> StudentStaff:
        """Resuelve el perfil de laborante del usuario autenticado por su email.

        Args:
            firebase_user (FirebaseUserSchema): Usuario autenticado con Firebase.

        Returns:
            StudentStaff: Perfil de laborante en estado aprobado.

        Raises:
            HTTPException: 403 si no tiene perfil o si su estado no es 'aprobado'.
        """
        staff = await application_call_repository.get_staff_by_email(
            self.session, firebase_user.email
        )
        if not staff:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="El usuario no tiene un perfil de laborante registrado.",
            )
        if staff.staff_status != StaffStatus.APPROVED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="El perfil del laborante no está aprobado.",
            )
        return staff

    async def _ensure_activity_staff_participation(
        self, activity_id: str, staff_id: int
    ) -> bool:
        """Asegura la participación de un laborante en una actividad.

        Si ya existe una participación activa no la duplica. Si existe con
        `attended=False`, la reactiva con `attended=None`.

        Returns:
            bool: True si creó o reactivó la participación; False si ya estaba
                activa o sin asistencia registrada.
        """
        participation = (
            await application_call_repository.get_activity_staff_by_activity_and_staff(
                self.session, activity_id, staff_id
            )
        )
        if participation is None:
            await application_call_repository.create_activity_staff(
                self.session, activity_id, staff_id
            )
            return True
        if participation.act_staff_attended is False:
            await application_call_repository.reactivate_activity_staff(
                self.session, participation, datetime.now(UTC)
            )
            return True
        return False

    async def _validate_open_call(self, call: ApplicationCall) -> None:
        """Valida que la convocatoria esté abierta.

        Raises:
            HTTPException: 409 si la convocatoria está cerrada.
        """
        if call.call_status != CallStatus.OPEN:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La convocatoria está cerrada; no se admiten más respuestas.",
            )

    async def _validate_population(
        self, call: ApplicationCall, staff: StudentStaff
    ) -> None:
        """Valida que la carrera del laborante esté dentro de la población convocada.

        Si la convocatoria no tiene filas en application_call_degrees, todas las
        carreras pueden postular.

        Raises:
            HTTPException: 403 si la carrera del laborante no está convocada.
        """
        degree_ids = await application_call_repository.list_degree_ids_by_call(
            self.session, call.id_call
        )
        if not degree_ids:
            return
        if staff.staff_id_degree not in degree_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="La carrera del laborante no está incluida en la población convocada.",
            )

    async def _validate_activity_and_degrees(
        self, data: ApplicationCallCreate
    ) -> Activity:
        """Valida que la actividad exista y que todas las carreras/facultades indicadas existan.

        Returns:
            Activity: La actividad convocada.

        Raises:
            HTTPException: 404 si la actividad no existe; 400 si alguna carrera o facultad no existe.
        """
        activity = await application_call_repository.get_activity_by_id(
            self.session, data.activity_id
        )
        if not activity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La actividad con id {data.activity_id} no existe en el sistema.",
            )
        if getattr(data, "faculty_ids", None):
            get_faculties_by_ids = getattr(
                application_call_repository, "get_faculties_by_ids", None
            )
            if get_faculties_by_ids is not None:
                found_faculties = await get_faculties_by_ids(
                    self.session, data.faculty_ids
                )
                found_faculty_ids = {f.id_faculty for f in found_faculties}
                missing = [f for f in data.faculty_ids if f not in found_faculty_ids]
                if missing:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Las facultades con id {missing} no existen en el sistema.",
                    )
        if getattr(data, "degree_ids", None):
            found = await application_call_repository.get_degrees_by_ids(
                self.session, data.degree_ids
            )
            found_ids = {d.id_degree for d in found}
            missing = [d for d in data.degree_ids if d not in found_ids]
            if missing:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Las carreras con id {missing} no existen en el sistema.",
                )
        return activity

    # --------------------------------------------------------------------------
    # Métodos públicos (Orquestadores de caso de uso)
    # --------------------------------------------------------------------------

    async def create_call(self, data: ApplicationCallCreate) -> ApplicationCallResponse:
        """Abre una convocatoria para una actividad con sus carreras destinatarias.

        Args:
            data (ApplicationCallCreate): Actividad convocada, carreras y/o facultades opcionales.

        Returns:
            ApplicationCallResponse: Convocatoria creada en estado 'abierta' con nómina elegible.

        Raises:
            HTTPException: 404 si la actividad no existe; 400 si una carrera o facultad
                no existe; 503 si falla la disponibilidad horaria o la expansión de
                facultades a carreras.
        """
        activity = await self._validate_activity_and_degrees(data)

        # Expandir facultades -> carreras y unificar con degree_ids
        degree_ids_set: set[int] = set(data.degree_ids or [])
        if data.faculty_ids:
            try:
                degrees_from_faculties = (
                    await application_call_repository.get_degrees_by_faculty_ids(
                        self.session, data.faculty_ids
                    )
                )
            except Exception as exc:
                logger.exception(
                    "No se pudieron expandir las facultades {} a carreras",
                    data.faculty_ids,
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="No se pudieron resolver las carreras de las facultades indicadas.",
                ) from exc
            for degree in degrees_from_faculties:
                degree_id = getattr(degree, "id_degree", degree)
                if degree_id is not None:
                    degree_ids_set.add(degree_id)

        final_degree_ids = sorted(degree_ids_set)

        eligible_staff_list = await self._load_eligible_staff(final_degree_ids)
        eligible_staff_list = await self._exclude_staff_with_schedule_conflict(
            activity, eligible_staff_list
        )

        try:
            call = await application_call_repository.create_call(
                self.session, data.activity_id
            )
            # Solo crear filas si hay carreras destino; si vacío -> convocatoria abierta a todas
            for degree_id in final_degree_ids:
                await application_call_repository.create_call_degree(
                    self.session, call.id_call, degree_id
                )
            await self.session.commit()
        except IntegrityError:
            # UNIQUE call_id_activity: la actividad ya tiene una convocatoria.
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La actividad ya tiene una convocatoria registrada.",
            )

        # Recarga con las carreras recién creadas para el DTO.
        call = await self._get_call_or_404(call.id_call)

        eligible_staff_response: list[EligibleStaffResponse] = []
        try:
            seen_staff_ids: set[int] = set()
            for staff in eligible_staff_list:
                staff_id = getattr(staff, "id_staff", None)
                if staff_id is None or staff_id in seen_staff_ids:
                    continue
                seen_staff_ids.add(staff_id)
                user = getattr(staff, "user", None)
                degree = getattr(staff, "degree", None)
                faculty = getattr(degree, "faculty", None) if degree else None
                eligible_staff_response.append(
                    EligibleStaffResponse(
                        id_staff=staff_id,
                        user_name=getattr(user, "user_name", "") or "",
                        user_lastname=getattr(user, "user_lastname", "") or "",
                        user_email=getattr(user, "user_email", "") or "",
                        degree_name=getattr(degree, "degree_name", "") or "",
                        faculty_name=getattr(faculty, "faculty_name", None)
                        if faculty
                        else None,
                    )
                )
        except Exception as exc:  # noqa: BLE001  # Enriquecimiento opcional del DTO: no bloquea la convocatoria
            logger.debug("No se pudo enriquecer la nómina de elegibles: {}", exc)
            eligible_staff_response = []

        response = self._build_call_response(call)
        response.eligible_staff = eligible_staff_response

        if self.notification_service is not None:
            try:
                recipients = [
                    recipient
                    for staff in eligible_staff_list
                    if (recipient := _recipient_from_staff(staff)) is not None
                ]
                names_by_id = {
                    link.call_degree_id_degree: link.degree.degree_name
                    for link in call.degrees
                }
                degree_names = [
                    names_by_id[degree_id]
                    for degree_id in final_degree_ids
                    if degree_id in names_by_id
                ]
                payload = CallOpenedPayload(
                    activity=self._build_activity_info(activity),
                    degree_names=degree_names,
                )
                self.notification_service.notify_call_opened(recipients, payload)
            except Exception:  # noqa: BLE001  # Un fallo de notificación nunca debe romper la creación de la convocatoria
                logger.exception(
                    "No se pudo notificar la apertura de la convocatoria {}",
                    call.id_call,
                )

        return response

    async def list_calls(self) -> list[ApplicationCallResponse]:
        """Lista todas las convocatorias con sus conteos por estado.

        Returns:
            list[ApplicationCallResponse]: Convocatorias ordenadas por fecha de creación.
        """
        calls = await application_call_repository.list_calls(self.session)
        call_ids = [call.id_call for call in calls]
        counts_by_call = (
            await application_call_repository.count_applications_by_calls(
                self.session, call_ids
            )
            if call_ids
            else {}
        )
        responses = []
        for call in calls:
            response = self._build_call_response(call)
            response.counts = self._counts_from_raw(
                counts_by_call.get(call.id_call, {})
            )
            responses.append(response)
        return responses

    async def list_available_calls(
        self, firebase_user: FirebaseUserSchema
    ) -> list[AvailableCallResponse]:
        """Lista las convocatorias abiertas visibles para el laborante autenticado.

        Args:
            firebase_user (FirebaseUserSchema): Laborante autenticado.

        Returns:
            list[AvailableCallResponse]: Convocatorias abiertas de su carrera (o
                sin restricción), ordenadas por fecha de inicio de la actividad,
                sin choques de horario y con su respuesta actual en `my_status`.

        Raises:
            HTTPException: 403 si no tiene perfil de laborante aprobado; 503 si no
                se puede verificar la disponibilidad horaria.
        """
        staff = await self._resolve_staff_or_403(firebase_user)
        rows = await application_call_repository.list_available_calls(
            self.session, staff.id_staff, staff.staff_id_degree
        )

        windows = await self._load_activity_windows_by_call(rows)
        results_by_window = await self._check_availability_for_windows(
            windows, [staff.id_staff]
        )
        busy_activity_ids = {
            window.activity_id
            for window in windows
            if any(
                result.is_busy
                for result in results_by_window.get(window.activity_id, {}).values()
            )
        }

        return [
            AvailableCallResponse(
                id_call=call.id_call,
                activity_id=call.call_id_activity,
                call_status=call.call_status,
                call_created_at=call.call_created_at,
                degree_ids=[degree.call_degree_id_degree for degree in call.degrees],
                my_status=application.application_status if application else None,
            )
            for call, application in rows
            if call.call_id_activity not in busy_activity_ids
        ]

    async def list_my_activities(
        self, firebase_user: FirebaseUserSchema
    ) -> list[MyActivityResponse]:
        """Lista las actividades en las que el laborante autenticado está asignado.

        Args:
            firebase_user (FirebaseUserSchema): Laborante autenticado.

        Returns:
            list[MyActivityResponse]: Participaciones ordenadas por fecha de
                asignación descendente. `call_status` es None cuando la
                asignación fue directa y la actividad no tiene convocatoria.

        Raises:
            HTTPException: 403 si no tiene perfil de laborante aprobado.
        """
        staff = await self._resolve_staff_or_403(firebase_user)
        rows = await application_call_repository.list_activity_staff_by_staff(
            self.session, staff.id_staff
        )
        return [
            MyActivityResponse(
                activity_id=participation.act_staff_id_activity,
                assigned_at=participation.act_staff_assigned_at,
                attended=participation.act_staff_attended,
                call_status=call_status,
            )
            for participation, call_status in rows
        ]

    async def get_call(self, call_id: int) -> ApplicationCallResponse:
        """Obtiene una convocatoria por su ID con sus conteos por estado.

        Args:
            call_id (int): Identificador de la convocatoria.

        Returns:
            ApplicationCallResponse: Convocatoria encontrada.

        Raises:
            HTTPException: 404 si la convocatoria no existe.
        """
        call = await self._get_call_or_404(call_id)
        response = self._build_call_response(call)
        response.counts = await self._get_counts(call.id_call)
        return response

    async def create_application(
        self,
        firebase_user: FirebaseUserSchema,
        call_id: int,
        data: CallApplicationCreate,
    ) -> CallApplicationResponse:
        """Postula (acepta o rechaza) al laborante autenticado en una convocatoria.

        Si el laborante ya respondió y la convocatoria sigue abierta, se actualiza
        su respuesta y se refresca la hora de llegada (decisión 1 del flujo).

        Args:
            firebase_user (FirebaseUserSchema): Laborante autenticado.
            call_id (int): Identificador de la convocatoria.
            data (CallApplicationCreate): Respuesta 'aceptada' o 'rechazada'.

        Returns:
            CallApplicationResponse: Postulación creada o actualizada.

        Raises:
            HTTPException: 404 sin convocatoria; 409 convocatoria cerrada;
                403 sin perfil, perfil no aprobado o carrera no convocada;
                409 por choque de horario o conflicto de unicidad;
                503 si no se puede verificar la disponibilidad horaria.
        """
        call = await self._get_call_or_404(call_id)
        await self._validate_open_call(call)
        staff = await self._resolve_staff_or_403(firebase_user)
        await self._validate_population(call, staff)

        new_status = ApplicationStatus(data.status)
        if (
            new_status == ApplicationStatus.ACCEPTED
            and self.schedule_service is not None
        ):
            activity = await application_call_repository.get_activity_by_id(
                self.session, call.call_id_activity
            )
            if activity is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="La actividad de la convocatoria no existe en el sistema.",
                )
            results = await self._check_activity_availability(
                activity, [staff.id_staff]
            )
            result = results.get(staff.id_staff)
            if result is not None and result.is_busy:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=self._format_conflict_detail(result.overlapping_blocks),
                )

        try:
            existing = (
                await application_call_repository.get_application_by_call_and_staff(
                    self.session, call_id, staff.id_staff
                )
            )
            if existing:
                if existing.application_status not in (
                    ApplicationStatus.ACCEPTED,
                    ApplicationStatus.REJECTED,
                ):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            "La postulación ya fue gestionada por el coordinador; "
                            "no se puede cambiar la respuesta."
                        ),
                    )
                application = (
                    await application_call_repository.refresh_application_response(
                        self.session, existing, new_status
                    )
                )
            else:
                application = await application_call_repository.create_application(
                    self.session, call_id, staff.id_staff, new_status
                )
            await self.session.commit()
        except IntegrityError:
            # Otra petición creó la fila a la vez (UNIQUE call+staff).
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ya existe una postulación de este laborante en la convocatoria.",
            )

        application = await self._get_application_or_404(application.id_application)
        return self._build_application_response(application)

    async def list_applications(self, call_id: int) -> list[CallApplicationResponse]:
        """Lista las postulaciones de una convocatoria ordenadas por llegada.

        Args:
            call_id (int): Identificador de la convocatoria.

        Returns:
            list[CallApplicationResponse]: Postulaciones ordenadas por
                application_responded_at ASC (primero en responder, primero).

        Raises:
            HTTPException: 404 si la convocatoria no existe.
        """
        await self._get_call_or_404(call_id)
        applications = await application_call_repository.list_applications_by_call(
            self.session, call_id
        )
        return [self._build_application_response(app) for app in applications]

    async def confirm_selection(
        self, call_id: int, data: ConfirmSelectionRequest
    ) -> ApplicationCallResponse:
        """Confirma la selección de laborantes y cierra la convocatoria en una sola transacción.

        En una única transacción:
        - Cada elegido pasa a 'seleccionada' y se registra en activity_staff (attended NULL).
        - Si ya existe una participación, no se duplica; si estaba en attended=False, se reactiva.
        - Las aceptadas restantes pasan a 'en_espera'.
        - Las rechazadas no cambian.
        - La convocatoria pasa a 'cerrada'.

        Args:
            call_id (int): Identificador de la convocatoria.
            data (ConfirmSelectionRequest): IDs de las postulaciones elegidas.

        Returns:
            ApplicationCallResponse: Convocatoria cerrada con sus conteos finales.

        Raises:
            HTTPException: 404 sin convocatoria; 409 si ya está cerrada;
                400 si un ID no pertenece a la convocatoria o no es elegible;
                409 por conflicto de unicidad en activity_staff.
        """
        call = await self._get_call_or_404(call_id)
        await self._validate_open_call(call)

        selected_ids = set(data.selected_ids)
        applications = await application_call_repository.list_applications_by_call(
            self.session, call_id
        )
        applications_by_id = {app.id_application: app for app in applications}

        # Validar antes de escribir: todos los IDs deben pertenecer a la convocatoria
        # y estar en estado aceptada o seleccionada (elegible).
        missing = selected_ids - set(applications_by_id.keys())
        if missing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Las postulaciones con id {sorted(missing)} no pertenecen "
                    f"a la convocatoria {call_id}."
                ),
            )
        ineligible = [
            app_id
            for app_id in selected_ids
            if applications_by_id[app_id].application_status
            not in (ApplicationStatus.ACCEPTED, ApplicationStatus.SELECTED)
        ]
        if ineligible:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Las postulaciones con id {sorted(ineligible)} no están en "
                    "estado 'aceptada' o 'seleccionada'; no son elegibles."
                ),
            )

        newly_selected: list[StudentStaff] = []
        try:
            for app_id in selected_ids:
                app = applications_by_id[app_id]
                if app.application_status != ApplicationStatus.SELECTED:
                    await application_call_repository.update_application_status(
                        self.session, app, ApplicationStatus.SELECTED
                    )
                    if await self._ensure_activity_staff_participation(
                        call.call_id_activity, app.application_id_staff
                    ):
                        newly_selected.append(app.student_staff)

            for app in applications:
                if (
                    app.id_application not in selected_ids
                    and app.application_status == ApplicationStatus.ACCEPTED
                ):
                    await application_call_repository.update_application_status(
                        self.session, app, ApplicationStatus.WAITLISTED
                    )

            await application_call_repository.update_call_status(
                self.session, call, CallStatus.CLOSED
            )
            await self.session.commit()
        except IntegrityError:
            # Un elegido ya tenía fila en activity_staff (asignación directa previa).
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Uno de los elegidos ya estaba registrado en activity_staff "
                    "para esta actividad; la selección fue revertida."
                ),
            )

        await self._notify_staff_assigned(
            call.call_id_activity,
            self._recipients_for_assignment(newly_selected),
            via_call=True,
        )

        call = await self._get_call_or_404(call_id)
        response = self._build_call_response(call)
        response.counts = await self._get_counts(call_id)
        return response

    async def update_application_status(
        self, call_id: int, application_id: int, data: ApplicationStatusUpdate
    ) -> CallApplicationResponse:
        """Cambia el estado de una postulación según el diagrama de transiciones.

        Transiciones permitidas:
        - aceptada ↔ rechazada: solo mientras la convocatoria esté abierta.
        - aceptada → seleccionada / en_espera (coordinador, con la convocatoria en cualquier estado).
        - en_espera → seleccionada: el coordinador suma después a la lista de espera.
        - seleccionada: sin salida en este servicio (bajas = attended false, fuera de alcance).

        Al pasar a 'seleccionada' se registra la fila en activity_staff. Si ya
        existe una participación, no se duplica; si estaba en attended=False,
        se reactiva.

        Args:
            call_id (int): Identificador de la convocatoria.
            application_id (int): Identificador de la postulación.
            data (ApplicationStatusUpdate): Nuevo estado deseado.

        Returns:
            CallApplicationResponse: Postulación con el estado actualizado.

        Raises:
            HTTPException: 404 si convocatoria o postulación no existe; 400 si la
                postulación no pertenece a la convocatoria o la transición no está
                permitida; 409 si activity_staff ya tiene la fila.
        """
        call = await self._get_call_or_404(call_id)
        application = await self._get_application_or_404(application_id)

        if application.application_id_call != call_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"La postulación con id {application_id} no pertenece "
                    f"a la convocatoria {call_id}."
                ),
            )

        current = application.application_status
        new_status = data.status
        if current == new_status:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"La postulación ya está en estado '{new_status.value}'.",
            )

        # Cambios de respuesta del laborante (aceptada ↔ rechazada): solo si está abierta.
        changing_response = {
            current,
            new_status,
        } <= {ApplicationStatus.ACCEPTED, ApplicationStatus.REJECTED}
        if changing_response:
            await self._validate_open_call(call)

        # Transiciones del coordinador permitidas.
        allowed_transitions = {
            (ApplicationStatus.ACCEPTED, ApplicationStatus.SELECTED),
            (ApplicationStatus.ACCEPTED, ApplicationStatus.WAITLISTED),
            (ApplicationStatus.WAITLISTED, ApplicationStatus.SELECTED),
        }
        if not changing_response and (current, new_status) not in allowed_transitions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Transición no permitida: de '{current.value}' a '{new_status.value}'."
                ),
            )

        should_notify = False
        try:
            updated = await application_call_repository.update_application_status(
                self.session, application, new_status
            )
            if new_status == ApplicationStatus.SELECTED:
                should_notify = await self._ensure_activity_staff_participation(
                    call.call_id_activity, application.application_id_staff
                )
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="El laborante ya estaba registrado en activity_staff para esta actividad.",
            )

        if should_notify:
            await self._notify_staff_assigned(
                call.call_id_activity,
                self._recipients_for_assignment([application.student_staff]),
                via_call=True,
            )

        updated = await self._get_application_or_404(application_id)
        return self._build_application_response(updated)

    async def list_staff_for_assignment(
        self,
        q: str | None = None,
        degree_id: int | None = None,
        faculty_id: int | None = None,
    ) -> list[StaffForAssignmentResponse]:
        """Lista laborantes aprobados para asignación directa a una actividad."""
        staff_list = await application_call_repository.search_staff_for_assignment(
            self.session, q=q, degree_id=degree_id, faculty_id=faculty_id
        )
        responses: list[StaffForAssignmentResponse] = []
        for staff in staff_list:
            user = staff.user if staff else None
            degree = staff.degree if staff else None
            faculty = degree.faculty if degree else None
            responses.append(
                StaffForAssignmentResponse(
                    id_staff=staff.id_staff,
                    user_name=getattr(user, "user_name", "") or "",
                    user_lastname=getattr(user, "user_lastname", "") or "",
                    user_email=getattr(user, "user_email", "") or "",
                    degree_name=getattr(degree, "degree_name", None),
                    faculty_name=getattr(faculty, "faculty_name", None),
                    staff_status=staff.staff_status.value,
                )
            )
        return responses

    async def assign_staff_directly(
        self, activity_id: str, data: DirectAssignmentRequest
    ):
        """Asigna un laborante directamente a una actividad (sin convocatoria).

        La asignación directa no valida disponibilidad horaria: es una decisión
        manual del coordinador y no forma parte del flujo de convocatorias.
        """
        activity = await application_call_repository.get_activity_by_id(
            self.session, activity_id
        )
        if not activity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La actividad con id {activity_id} no existe en el sistema.",
            )

        staff = await application_call_repository.get_staff_by_id(
            self.session, data.staff_id
        )
        if not staff:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No se encontró el laborante con id {data.staff_id}.",
            )
        if staff.staff_status != StaffStatus.APPROVED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="El perfil del laborante no está aprobado.",
            )

        try:
            participation = await application_call_repository.create_activity_staff(
                self.session, activity_id, staff.id_staff
            )
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="El laborante ya está asignado a esta actividad.",
            )

        await self._notify_staff_assigned(
            activity_id,
            self._recipients_for_assignment([staff]),
            via_call=False,
            activity=activity,
        )

        return participation

    async def list_activity_recipients(self, activity_id: str) -> list[RecipientInfo]:
        """Lista los laborantes de una actividad como destinatarios de correo.

        Excluye a quienes tienen `attended = False` y a quienes no tienen correo.

        Args:
            activity_id (str): Identificador de la actividad (id Google Calendar).

        Returns:
            list[RecipientInfo]: Destinatarios válidos.
        """
        rows = await application_call_repository.list_activity_staff_by_activity(
            self.session, activity_id
        )
        recipients: list[RecipientInfo] = []
        for row in rows:
            if row.act_staff_attended is False:
                continue
            if (recipient := _recipient_from_staff(row.student_staff)) is not None:
                recipients.append(recipient)
        return recipients
