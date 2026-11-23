"""Servicio de lógica de negocio para invitaciones directas a actividades."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import Activity, ActivityStatus
from app.modules.application_call.models.activity_invitation_model import (
    ActivityInvitation,
    InvitationStatus,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.application_call.repositories import (
    application_call_repository,
)
from app.modules.application_call.schemas.invitation_schema import (
    InvitationActivityResponse,
    InvitationRespondRequest,
    InvitationResponse,
)
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.shared.notifications.schemas.notification_schema import (
    ActivityInfo,
    RecipientInfo,
    StaffAssignedPayload,
)

if TYPE_CHECKING:
    from app.shared.calendar.services.calendar_service import CalendarService
    from app.shared.notifications.services.notification_service import (
        NotificationService,
    )


def _is_activity_available(activity: Activity, now: datetime) -> bool:
    """Indica si la actividad sigue programada y no ha terminado."""
    return (
        activity.activity_status == ActivityStatus.SCHEDULED
        and now < activity.activity_end_datetime
    )


class InvitationService:
    """Servicio de negocio para gestionar invitaciones directas."""

    def __init__(
        self,
        session: AsyncSession,
        calendar_service: CalendarService | None = None,
        notification_service: NotificationService | None = None,
    ) -> None:
        self.session = session
        self.calendar_service = calendar_service
        self.notification_service = notification_service

    async def _resolve_staff_or_403(
        self, firebase_user: FirebaseUserSchema
    ) -> StudentStaff:
        """Resuelve el perfil aprobado del laborante autenticado."""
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

    def _build_activity_response(
        self, activity: Activity
    ) -> InvitationActivityResponse:
        """Arma el resumen de la actividad incluido en la invitación."""
        return InvitationActivityResponse(
            activity_id=activity.id_activity,
            activity_type=activity.activity_type,
            activity_status=activity.activity_status,
            activity_start_datetime=activity.activity_start_datetime,
            activity_end_datetime=activity.activity_end_datetime,
            activity_hourly_payment=activity.activity_hourly_payment,
        )

    def _build_invitation_response(
        self,
        invitation: ActivityInvitation,
        activity: Activity,
        staff: StudentStaff,
        sent_at: datetime,
    ) -> InvitationResponse:
        """Arma la respuesta de una invitación con sus datos asociados."""
        user = staff.user
        degree = staff.degree
        staff_name = None
        if user is not None:
            staff_name = f"{user.user_name} {user.user_lastname}".strip()
        return InvitationResponse(
            id_invitation=invitation.id_invitation,
            activity_id=activity.id_activity,
            staff_id=staff.id_staff,
            status=invitation.invitation_status,
            sent_at=sent_at,
            responded_at=invitation.invitation_responded_at,
            activity=self._build_activity_response(activity),
            staff_name=staff_name,
            staff_email=user.user_email if user is not None else None,
            degree_name=degree.degree_name if degree is not None else None,
        )

    async def _get_activity_or_404(self, activity_id: str) -> Activity:
        """Obtiene una actividad o lanza 404 si no existe."""
        activity = await application_call_repository.get_activity_by_id(
            self.session, activity_id
        )
        if not activity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La actividad con id {activity_id} no existe en el sistema.",
            )
        return activity

    def _deduplicate_staff_ids(self, staff_ids: list[int]) -> list[int]:
        """Deduplica los IDs de laborantes preservando su orden de entrada."""
        unique_staff_ids = list(dict.fromkeys(staff_ids))
        if not unique_staff_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debe indicar al menos un laborante para invitar.",
            )
        return unique_staff_ids

    def _ensure_activity_available(
        self, activity: Activity, now: datetime, action: str
    ) -> None:
        """Valida que la actividad siga disponible para la acción indicada."""
        if not _is_activity_available(activity, now):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"La actividad no está disponible para {action}: debe "
                    "estar programada y no haber terminado."
                ),
            )

    async def _get_approved_staff(self, staff_ids: list[int]) -> list[StudentStaff]:
        """Obtiene y valida los laborantes aprobados en una sola consulta."""
        staff_by_id = {
            staff.id_staff: staff
            for staff in await application_call_repository.get_staff_by_ids(
                self.session, staff_ids
            )
        }
        staff_list: list[StudentStaff] = []
        for staff_id in staff_ids:
            staff = staff_by_id.get(staff_id)
            if not staff:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"No se encontró el laborante con id {staff_id}.",
                )
            if staff.staff_status != StaffStatus.APPROVED:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"El perfil del laborante con id {staff_id} no está aprobado.",
                )
            staff_list.append(staff)
        return staff_list

    async def _get_existing_invitations(
        self, activity_id: str, staff_list: list[StudentStaff]
    ) -> list[ActivityInvitation | None]:
        """Obtiene las invitaciones existentes alineadas con los laborantes."""
        invitations = await application_call_repository.list_invitations_by_activity_and_staff_ids(
            self.session,
            activity_id,
            [staff.id_staff for staff in staff_list],
        )
        invitations_by_staff = {
            invitation.invitation_id_staff: invitation for invitation in invitations
        }
        return [invitations_by_staff.get(staff.id_staff) for staff in staff_list]

    async def _ensure_no_active_participation(
        self, activity_id: str, staff_list: list[StudentStaff]
    ) -> None:
        """Rechaza invitar a laborantes ya asignados a la actividad."""
        participations = await application_call_repository.list_activity_staff_by_activity_and_staff_ids(
            self.session,
            activity_id,
            [staff.id_staff for staff in staff_list],
        )
        participation_by_staff: dict[int, ActivityStaff] = {
            participation.act_staff_id_staff: participation
            for participation in participations
        }
        for staff in staff_list:
            participation = participation_by_staff.get(staff.id_staff)
            if (
                participation is not None
                and participation.act_staff_attended is not False
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"El laborante con id {staff.id_staff} ya está asignado "
                        "a esta actividad."
                    ),
                )

    def _ensure_no_accepted_invitation(
        self,
        staff_list: list[StudentStaff],
        existing_invitations: list[ActivityInvitation | None],
    ) -> None:
        """Rechaza reinvitar a un laborante que ya aceptó."""
        for staff, invitation in zip(staff_list, existing_invitations, strict=True):
            if (
                invitation is not None
                and invitation.invitation_status == InvitationStatus.ACCEPTED
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"El laborante con id {staff.id_staff} ya aceptó una "
                        "invitación para esta actividad."
                    ),
                )

    async def _create_or_resend_invitations(
        self,
        activity: Activity,
        staff_list: list[StudentStaff],
        existing_invitations: list[ActivityInvitation | None],
        now: datetime,
    ) -> list[InvitationResponse]:
        """Crea o reenvía las invitaciones y confirma la transacción."""
        responses: list[InvitationResponse] = []
        try:
            for staff, invitation in zip(staff_list, existing_invitations, strict=True):
                if invitation is None:
                    invitation = await application_call_repository.create_invitation(
                        self.session, activity.id_activity, staff.id_staff
                    )
                    invitation.invitation_status = InvitationStatus.PENDING
                    invitation.invitation_sent_at = now
                else:
                    await application_call_repository.reset_invitation_for_resend(
                        self.session, invitation, now
                    )
                responses.append(
                    self._build_invitation_response(invitation, activity, staff, now)
                )
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "No se pudieron registrar las invitaciones porque una de "
                    "ellas ya existía para esta actividad."
                ),
            )
        return responses

    async def create_invitations(
        self, activity_id: str, staff_ids: list[int]
    ) -> list[InvitationResponse]:
        """Crea o reenvía invitaciones directas a una actividad.

        Args:
            activity_id (str): Identificador de la actividad.
            staff_ids (list[int]): Identificadores de los laborantes a invitar.

        Returns:
            list[InvitationResponse]: Invitaciones creadas o reenviadas.

        Raises:
            HTTPException: 400 si no se recibe ningún laborante; 404 si la
                actividad o algún laborante no existe; 403 si el laborante no
                está aprobado; 409 si la actividad no está disponible, si el
                laborante ya está asignado o si alguna invitación ya fue
                aceptada.
        """
        unique_staff_ids = self._deduplicate_staff_ids(staff_ids)
        activity = await self._get_activity_or_404(activity_id)
        now = datetime.now(UTC)
        self._ensure_activity_available(activity, now, "invitaciones")
        staff_list = await self._get_approved_staff(unique_staff_ids)
        existing_invitations = await self._get_existing_invitations(
            activity_id, staff_list
        )
        await self._ensure_no_active_participation(activity_id, staff_list)
        self._ensure_no_accepted_invitation(staff_list, existing_invitations)
        return await self._create_or_resend_invitations(
            activity, staff_list, existing_invitations, now
        )

    async def list_my_invitations(
        self, firebase_user: FirebaseUserSchema
    ) -> list[InvitationResponse]:
        """Lista las invitaciones directas del laborante autenticado.

        Args:
            firebase_user (FirebaseUserSchema): Laborante autenticado.

        Returns:
            list[InvitationResponse]: Invitaciones ordenadas por envío descendente.

        Raises:
            HTTPException: 403 si no tiene perfil de laborante aprobado.
        """
        staff = await self._resolve_staff_or_403(firebase_user)
        invitations = await application_call_repository.list_invitations_by_staff(
            self.session, staff.id_staff
        )
        return [
            self._build_invitation_response(
                invitation,
                invitation.activity,
                invitation.student_staff,
                invitation.invitation_sent_at,
            )
            for invitation in invitations
        ]

    async def list_activity_invitations(
        self, activity_id: str
    ) -> list[InvitationResponse]:
        """Lista las invitaciones directas de una actividad.

        Args:
            activity_id (str): Identificador de la actividad.

        Returns:
            list[InvitationResponse]: Invitaciones ordenadas por envío descendente.

        Raises:
            HTTPException: 404 si la actividad no existe.
        """
        activity = await application_call_repository.get_activity_by_id(
            self.session, activity_id
        )
        if not activity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La actividad con id {activity_id} no existe en el sistema.",
            )
        invitations = await application_call_repository.list_invitations_by_activity(
            self.session, activity_id
        )
        return [
            self._build_invitation_response(
                invitation,
                activity,
                invitation.student_staff,
                invitation.invitation_sent_at,
            )
            for invitation in invitations
        ]

    async def _get_owned_pending_invitation(
        self, invitation_id: int, staff: StudentStaff
    ) -> ActivityInvitation:
        """Obtiene la invitación pendiente del laborante autenticado."""
        invitation = await application_call_repository.get_invitation_by_id(
            self.session, invitation_id
        )
        if not invitation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La invitación con id {invitation_id} no existe.",
            )
        if invitation.invitation_id_staff != staff.id_staff:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="La invitación no pertenece al laborante autenticado.",
            )
        if invitation.invitation_status != InvitationStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La invitación ya fue respondida.",
            )
        return invitation

    async def _sync_participation_on_accept(
        self, activity_id: str, staff_id: int, now: datetime
    ) -> None:
        """Crea o reactiva la participación del laborante al aceptar."""
        participation = (
            await application_call_repository.get_activity_staff_by_activity_and_staff(
                self.session, activity_id, staff_id
            )
        )
        if participation is None:
            await application_call_repository.create_activity_staff(
                self.session, activity_id, staff_id
            )
        elif participation.act_staff_attended is False:
            await application_call_repository.reactivate_activity_staff(
                self.session, participation, now
            )

    async def _update_and_commit_invitation_response(
        self,
        invitation: ActivityInvitation,
        activity: Activity,
        staff: StudentStaff,
        new_status: InvitationStatus,
        now: datetime,
    ) -> InvitationResponse:
        """Actualiza la invitación, arma la respuesta y confirma la transacción."""
        await application_call_repository.update_invitation_response(
            self.session, invitation, new_status, now
        )
        response = self._build_invitation_response(
            invitation,
            activity,
            staff,
            invitation.invitation_sent_at,
        )
        await self.session.commit()
        return response

    async def respond_to_invitation(
        self,
        invitation_id: int,
        firebase_user: FirebaseUserSchema,
        data: InvitationRespondRequest,
    ) -> InvitationResponse:
        """Registra la respuesta del laborante a una invitación directa.

        Args:
            invitation_id (int): Identificador de la invitación.
            firebase_user (FirebaseUserSchema): Laborante autenticado.
            data (InvitationRespondRequest): Respuesta aceptada o rechazada.

        Returns:
            InvitationResponse: Invitación actualizada.

        Raises:
            HTTPException: 404 si la invitación no existe; 403 si no pertenece
                al laborante; 409 si ya fue respondida o si la actividad no
                está disponible.
        """
        staff = await self._resolve_staff_or_403(firebase_user)
        invitation = await self._get_owned_pending_invitation(invitation_id, staff)
        activity = invitation.activity
        now = datetime.now(UTC)
        self._ensure_activity_available(activity, now, "responder")
        new_status = InvitationStatus(data.status)
        try:
            if new_status == InvitationStatus.ACCEPTED:
                await self._sync_participation_on_accept(
                    activity.id_activity, staff.id_staff, now
                )
            result = await self._update_and_commit_invitation_response(
                invitation, activity, staff, new_status, now
            )
            if new_status == InvitationStatus.ACCEPTED:
                await self._notify_invitation_accepted(activity, staff)
            return result
        except IntegrityError:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "No se pudo registrar la respuesta porque el laborante ya "
                    "estaba asignado a esta actividad."
                ),
            )

    def _build_activity_info(self, activity: Activity) -> ActivityInfo:
        """Arma los datos planos de la actividad para los correos de notificación."""
        title = f"Actividad ({activity.activity_type.value})"
        description = ""
        location = ""
        if self.calendar_service is not None:
            try:
                event = self.calendar_service.get_event(activity.id_activity)
                title = event.summary or title
                description = event.description or ""
                location = event.location or ""
            except Exception as exc:  # noqa: BLE001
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

    async def _notify_invitation_accepted(
        self, activity: Activity, staff: StudentStaff
    ) -> None:
        """Encola el correo de confirmación de asignación al aceptar una invitación."""
        if self.notification_service is None:
            return
        try:
            full_activity = await application_call_repository.get_activity_by_id(
                self.session, activity.id_activity
            )
            target_activity = full_activity or activity
            user = staff.user
            if not user or not user.user_email:
                return
            recipients = [
                RecipientInfo(
                    name=f"{user.user_name} {user.user_lastname}".strip()
                    or user.user_email,
                    email=user.user_email,
                )
            ]
            payload = StaffAssignedPayload(
                activity=self._build_activity_info(target_activity),
                via_call=False,
            )
            self.notification_service.notify_staff_assigned(recipients, payload)
        except Exception:  # noqa: BLE001
            logger.exception(
                "No se pudo notificar la asignación por aceptación de invitación para {}",
                activity.id_activity,
            )
