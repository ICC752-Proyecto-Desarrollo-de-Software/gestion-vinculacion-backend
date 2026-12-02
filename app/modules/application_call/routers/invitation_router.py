"""Router de endpoints REST para invitaciones directas a actividades."""

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.core.database.session import get_db
from app.modules.application_call.schemas.invitation_schema import (
    InvitationCreateRequest,
    InvitationRespondRequest,
    InvitationResponse,
)
from app.modules.application_call.services.invitation_service import InvitationService
from app.shared.calendar.services.calendar_service import (
    CalendarService,
    get_calendar_service,
)
from app.shared.notifications.services.notification_service import (
    NotificationService,
    get_notification_service,
)

router = APIRouter(
    prefix="/application-call/invitations",
    tags=["Invitaciones"],
)


@router.post(
    "/",
    response_model=list[InvitationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Crear o reenviar invitaciones directas a una actividad (Solo Coordinador)",
)
async def create_invitations(
    data: InvitationCreateRequest,
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
) -> list[InvitationResponse]:
    """Crea invitaciones nuevas o reenvía las existentes a los laborantes indicados."""
    service = InvitationService(
        db,
        calendar_service=calendar_service,
        notification_service=notification_service,
    )
    return await service.create_invitations(data.activity_id, data.staff_ids)


@router.get(
    "/me",
    response_model=list[InvitationResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar las invitaciones del laborante autenticado (Solo Laborante)",
)
async def list_my_invitations(
    db: AsyncSession = Depends(get_db),
    student_staff: FirebaseUserSchema = Depends(student_staff_guard),
) -> list[InvitationResponse]:
    """Retorna las invitaciones directas recibidas por el laborante autenticado."""
    service = InvitationService(db)
    return await service.list_my_invitations(student_staff)


@router.get(
    "/activity/{activity_id}",
    response_model=list[InvitationResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar las invitaciones de una actividad (Solo Coordinador)",
)
async def list_activity_invitations(
    activity_id: str = Path(..., description="Identificador de la actividad"),
    db: AsyncSession = Depends(get_db),
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> list[InvitationResponse]:
    """Retorna las invitaciones directas asociadas a una actividad."""
    service = InvitationService(db)
    return await service.list_activity_invitations(activity_id)


@router.patch(
    "/{invitation_id}",
    response_model=InvitationResponse,
    status_code=status.HTTP_200_OK,
    summary="Aceptar o rechazar una invitación directa (Solo Laborante)",
)
async def respond_to_invitation(
    data: InvitationRespondRequest,
    invitation_id: int = Path(..., ge=1, description="Identificador de la invitación"),
    db: AsyncSession = Depends(get_db),
    student_staff: FirebaseUserSchema = Depends(student_staff_guard),
    calendar_service: CalendarService = Depends(get_calendar_service),
    notification_service: NotificationService = Depends(get_notification_service),
) -> InvitationResponse:
    """Registra la respuesta del laborante autenticado a una invitación directa."""
    service = InvitationService(
        db,
        calendar_service=calendar_service,
        notification_service=notification_service,
    )
    return await service.respond_to_invitation(invitation_id, student_staff, data)
