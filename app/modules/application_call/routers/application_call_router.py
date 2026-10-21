"""Router de endpoints REST para el módulo application_call (maqueta)."""

from fastapi import APIRouter, Depends, status

from app.auth.guards.auth_guard import coordinator_guard, student_staff_guard
from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.application_call.schemas.application_call_schema import (
    ApplicationAttendResponse,
    ApplicationCallAssignRequest,
    ApplicationCallAssignResponse,
    ApplicationCallCreate,
    ApplicationCallResponse,
)
from app.modules.application_call.services.application_call_service import (
    ApplicationCallService,
)

router = APIRouter(
    prefix="/application-call",
    tags=["Convocatorias"],
)


@router.get(
    "/status",
    status_code=status.HTTP_200_OK,
    summary="Verificar estado del módulo de convocatorias",
)
async def application_call_module_status() -> dict[str, str]:
    """Comprueba que el router del módulo de convocatorias está operativo."""
    return {"status": "ok", "message": "El módulo application_call está operativo."}


@router.post(
    "/",
    response_model=ApplicationCallResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Abrir una convocatoria para una actividad (Solo Coordinador)",
)
async def create_application_call(
    data: ApplicationCallCreate,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> ApplicationCallResponse:
    """Abre una convocatoria (application_call) filtrando por facultades/carreras.

    Registra a los laborantes de `invited_staff_ids` como asistentes pendientes de
    confirmar disponibilidad. `invited_staff_ids` es temporal en la maqueta: el
    backend final lo derivará de los filtros contra student_staff.
    """
    service = ApplicationCallService()
    return service.create_application_call(data)


@router.get(
    "/",
    response_model=list[ApplicationCallResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar convocatorias (Solo Coordinador)",
)
async def list_application_calls(
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> list[ApplicationCallResponse]:
    """Retorna todas las convocatorias registradas con sus conteos de asistentes."""
    service = ApplicationCallService()
    return service.list_application_calls()


@router.get(
    "/{application_id}",
    response_model=ApplicationCallResponse,
    status_code=status.HTTP_200_OK,
    summary="Obtener una convocatoria por ID (Solo Coordinador)",
)
async def get_application_call(
    application_id: int,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> ApplicationCallResponse:
    """Retorna una convocatoria por su identificador con sus conteos de asistentes."""
    service = ApplicationCallService()
    return service.get_application_call(application_id)


@router.get(
    "/{application_id}/asistentes",
    response_model=list[ApplicationAttendResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar asistentes de una convocatoria (Solo Coordinador)",
)
async def list_application_attends(
    application_id: int,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> list[ApplicationAttendResponse]:
    """Retorna los registros application_attend de una convocatoria con su estado."""
    service = ApplicationCallService()
    return service.list_attends(application_id)


@router.post(
    "/{application_id}/asignar",
    response_model=ApplicationCallAssignResponse,
    status_code=status.HTTP_200_OK,
    summary="Aceptar laborantes confirmados en la convocatoria (Solo Coordinador)",
)
async def assign_application_staff(
    application_id: int,
    data: ApplicationCallAssignRequest,
    coordinator: FirebaseUserSchema = Depends(coordinator_guard),
) -> ApplicationCallAssignResponse:
    """Marca `approved = true` a los laborantes elegidos por el coordinador.

    Solo pueden ser aceptados laborantes que ya confirmaron su disponibilidad
    (attend_date con valor); el resto queda disponible para una elección posterior.
    """
    service = ApplicationCallService()
    return service.assign_staff(application_id, data.staff_ids)


@router.get(
    "/me/invitaciones",
    response_model=list[ApplicationAttendResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar mis invitaciones pendientes de confirmar (Laborante)",
)
async def list_my_invitations(
    student: FirebaseUserSchema = Depends(student_staff_guard),
) -> list[ApplicationAttendResponse]:
    """Retorna las invitaciones de asistencia pendientes de confirmación.

    MAQUETA: sin el vínculo token → student_staff no se filtra por laborante;
    devuelve todas las invitaciones pendientes.
    """
    service = ApplicationCallService()
    return service.list_my_attends()


@router.post(
    "/me/invitaciones/{attend_id}/confirmar",
    response_model=ApplicationAttendResponse,
    status_code=status.HTTP_200_OK,
    summary="Confirmar mi disponibilidad para una invitación (Laborante)",
)
async def confirm_my_invitation(
    attend_id: int,
    student: FirebaseUserSchema = Depends(student_staff_guard),
) -> ApplicationAttendResponse:
    """Registra la confirmación de disponibilidad del laborante (attend_date).

    MAQUETA: no se valida que el registro pertenezca al usuario autenticado;
    se agregará con la implementación real contra student_staff.
    """
    service = ApplicationCallService()
    return service.confirm_attend(attend_id)
