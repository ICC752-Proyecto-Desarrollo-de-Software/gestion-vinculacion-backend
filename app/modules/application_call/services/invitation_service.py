"""Servicio de lógica de negocio para invitaciones directas a actividades."""

from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.activities.models.activity_model import Activity, ActivityStatus
from app.modules.application_call.models.activity_invitation_model import (
    ActivityInvitation,
    InvitationStatus,
)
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


def _is_activity_available(activity: Activity, now: datetime) -> bool:
    """Indica si la actividad sigue programada y no ha terminado."""
    return (
        activity.activity_status == ActivityStatus.SCHEDULED
        and now < activity.activity_end_datetime
    )


class InvitationService:
    """Servicio de negocio para gestionar invitaciones directas."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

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
                está aprobado; 409 si la actividad no está disponible o si
                alguna invitación ya fue aceptada.
        """
        unique_staff_ids = list(dict.fromkeys(staff_ids))
        if not unique_staff_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debe indicar al menos un laborante para invitar.",
            )

        activity = await application_call_repository.get_activity_by_id(
            self.session, activity_id
        )
        if not activity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La actividad con id {activity_id} no existe en el sistema.",
            )

        now = datetime.now(UTC)
        if not _is_activity_available(activity, now):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "La actividad no está disponible para invitaciones: debe "
                    "estar programada y no haber terminado."
                ),
            )

        staff_list: list[StudentStaff] = []
        for staff_id in unique_staff_ids:
            staff = await application_call_repository.get_staff_by_id(
                self.session, staff_id
            )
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

        existing_invitations: list[ActivityInvitation | None] = []
        for staff in staff_list:
            invitation = (
                await application_call_repository.get_invitation_by_activity_and_staff(
                    self.session, activity_id, staff.id_staff
                )
            )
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
            existing_invitations.append(invitation)

        responses: list[InvitationResponse] = []
        try:
            for staff, invitation in zip(staff_list, existing_invitations, strict=True):
                if invitation is None:
                    invitation = await application_call_repository.create_invitation(
                        self.session, activity_id, staff.id_staff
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

        activity = invitation.activity
        now = datetime.now(UTC)
        if not _is_activity_available(activity, now):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "La actividad no está disponible para responder: debe "
                    "estar programada y no haber terminado."
                ),
            )

        new_status = InvitationStatus(data.status)
        try:
            if new_status == InvitationStatus.ACCEPTED:
                participation = await application_call_repository.get_activity_staff_by_activity_and_staff(
                    self.session, activity.id_activity, staff.id_staff
                )
                if participation is None:
                    await application_call_repository.create_activity_staff(
                        self.session, activity.id_activity, staff.id_staff
                    )
                elif participation.act_staff_attended is False:
                    await application_call_repository.reactivate_activity_staff(
                        self.session, participation, now
                    )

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
        except IntegrityError:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "No se pudo registrar la respuesta porque el laborante ya "
                    "estaba asignado a esta actividad."
                ),
            )

        return response
