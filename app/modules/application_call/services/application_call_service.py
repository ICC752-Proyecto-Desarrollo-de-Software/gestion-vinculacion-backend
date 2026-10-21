"""Servicio de lógica de negocio para el módulo application_call (MAQUETA).

Implementación temporal en memoria (diccionarios a nivel de módulo) que simula el
comportamiento del servicio real mientras se aprueba el esquema de base de datos:

- Los datos viven solo durante la ejecución del proceso y se pierden al reiniciar.
- No hay persistencia ni dependencia de SQLAlchemy/repositorios.
- `faculty_filter` y `degree_filter` se guardan pero no se usan para derivar
  automáticamente los invitados (por eso `ApplicationCallCreate` incluye
  `invited_staff_ids` como dato temporal).
- No se valida propiedad de los datos por laborante (no existe aún el vínculo
  email/token → student_staff); se agregará con la implementación real.
"""

from datetime import datetime

from fastapi import HTTPException, status

from app.modules.application_call.schemas.application_call_schema import (
    ApplicationAttendResponse,
    ApplicationCallAssignResponse,
    ApplicationCallCreate,
    ApplicationCallResponse,
    AttendCounts,
)

# --------------------------------------------------------------------------
# Estado en memoria (simula las tablas application_call y application_attend)
# --------------------------------------------------------------------------
_application_calls: dict[int, dict] = {}
_application_attends: dict[int, dict] = {}
_next_call_id = 1
_next_attend_id = 1


class ApplicationCallService:
    """Servicio de negocio para la gestión de convocatorias (maqueta en memoria)."""

    # --------------------------------------------------------------------------
    # Métodos privados de mapeo (DTO builders)
    # --------------------------------------------------------------------------

    def _build_attend(self, attend: dict) -> ApplicationAttendResponse:
        """Construye el DTO ApplicationAttendResponse a partir de la fila en memoria."""
        return ApplicationAttendResponse(
            id_attend=attend["id_attend"],
            application_id=attend["application_id"],
            staff_id=attend["staff_id"],
            attend_date=attend["attend_date"],
            approved=attend["approved"],
        )

    def _build_call_response(self, call: dict) -> ApplicationCallResponse:
        """Construye el DTO ApplicationCallResponse a partir de la fila en memoria."""
        return ApplicationCallResponse(
            id_application=call["id_application"],
            activity_id=call["activity_id"],
            faculty_filter=call["faculty_filter"],
            degree_filter=call["degree_filter"],
            created_at=call["created_at"],
            attend_counts=self._count_attends(call["id_application"]),
        )

    # --------------------------------------------------------------------------
    # Métodos privados de conteo y validación
    # --------------------------------------------------------------------------

    def _count_attends(self, call_id: int) -> AttendCounts:
        """Cuenta los asistentes de una convocatoria por estado (pendiente/confirmado/aprobado)."""
        counts = AttendCounts()
        for attend in _application_attends.values():
            if attend["application_id"] != call_id:
                continue
            if attend["attend_date"] is None:
                counts.pendiente += 1
            elif attend["approved"]:
                counts.aprobado += 1
            else:
                counts.confirmado += 1
        return counts

    def _get_call_or_404(self, call_id: int) -> dict:
        """Obtiene una convocatoria por su ID o lanza 404 si no existe."""
        call = _application_calls.get(call_id)
        if not call:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No se encontró la convocatoria con id {call_id}.",
            )
        return call

    def _get_attend_or_404(self, attend_id: int) -> dict:
        """Obtiene un asistente por su ID o lanza 404 si no existe."""
        attend = _application_attends.get(attend_id)
        if not attend:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No se encontró el registro de asistencia con id {attend_id}.",
            )
        return attend

    # --------------------------------------------------------------------------
    # Métodos públicos (Orquestadores de caso de uso)
    # --------------------------------------------------------------------------

    def create_application_call(
        self, data: ApplicationCallCreate
    ) -> ApplicationCallResponse:
        """Crea una convocatoria y registra a los laborantes invitados como pendientes.

        Args:
            data (ApplicationCallCreate): Datos de la convocatoria y lista temporal
                de laborantes invitados.

        Returns:
            ApplicationCallResponse: Convocatoria creada con sus asistentes en estado
            'pendiente' (attend_date = None).
        """
        global _next_call_id, _next_attend_id

        call_id = _next_call_id
        _next_call_id += 1

        _application_calls[call_id] = {
            "id_application": call_id,
            "activity_id": data.activity_id,
            "faculty_filter": data.faculty_filter,
            "degree_filter": data.degree_filter,
            "created_at": datetime.now(),
        }

        for staff_id in data.invited_staff_ids:
            _application_attends[_next_attend_id] = {
                "id_attend": _next_attend_id,
                "application_id": call_id,
                "staff_id": staff_id,
                "attend_date": None,
                "approved": False,
            }
            _next_attend_id += 1

        return self._build_call_response(_application_calls[call_id])

    def list_application_calls(self) -> list[ApplicationCallResponse]:
        """Lista todas las convocatorias registradas con sus conteos de asistentes.

        Returns:
            list[ApplicationCallResponse]: Convocatorias ordenadas por fecha de creación.
        """
        calls = sorted(
            _application_calls.values(), key=lambda call: call["created_at"]
        )
        return [self._build_call_response(call) for call in calls]

    def get_application_call(self, call_id: int) -> ApplicationCallResponse:
        """Obtiene una convocatoria por su ID con sus conteos de asistentes.

        Args:
            call_id (int): Identificador de la convocatoria.

        Returns:
            ApplicationCallResponse: Convocatoria encontrada.

        Raises:
            HTTPException: 404 si la convocatoria no existe.
        """
        call = self._get_call_or_404(call_id)
        return self._build_call_response(call)

    def list_attends(self, call_id: int) -> list[ApplicationAttendResponse]:
        """Lista los asistentes (application_attend) de una convocatoria.

        Args:
            call_id (int): Identificador de la convocatoria.

        Returns:
            list[ApplicationAttendResponse]: Asistentes de la convocatoria.

        Raises:
            HTTPException: 404 si la convocatoria no existe.
        """
        self._get_call_or_404(call_id)
        attends = sorted(
            (
                attend
                for attend in _application_attends.values()
                if attend["application_id"] == call_id
            ),
            key=lambda attend: attend["id_attend"],
        )
        return [self._build_attend(attend) for attend in attends]

    def confirm_attend(self, attend_id: int) -> ApplicationAttendResponse:
        """Registra la confirmación de disponibilidad de un laborante (attend_date).

        En la implementación real, el guard de laborante validará que el registro
        pertenezca al usuario autenticado; en esta maqueta solo se valida existencia.

        Args:
            attend_id (int): Identificador del registro de asistencia.

        Returns:
            ApplicationAttendResponse: Registro con la fecha de confirmación seteada.

        Raises:
            HTTPException: 404 si el registro no existe, 409 si ya fue confirmado.
        """
        attend = self._get_attend_or_404(attend_id)
        if attend["attend_date"] is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La disponibilidad de este registro ya fue confirmada.",
            )

        attend["attend_date"] = datetime.now()
        return self._build_attend(attend)

    def assign_staff(
        self, call_id: int, staff_ids: list[int]
    ) -> ApplicationCallAssignResponse:
        """Acepta laborantes confirmados de una convocatoria (application_attend.approved).

        Solo pueden ser aceptados laborantes que ya confirmaron su disponibilidad
        (attend_date con valor); el resto queda como 'confirmado' para elección futura.

        Args:
            call_id (int): Identificador de la convocatoria.
            staff_ids (list[int]): Laborantes que el coordinador elige aceptar.

        Returns:
            ApplicationCallAssignResponse: Laborantes aceptados en la convocatoria.

        Raises:
            HTTPException: 404 si la convocatoria o el asistente no existe,
                400 si el laborante no confirmó su disponibilidad.
        """
        self._get_call_or_404(call_id)

        for staff_id in staff_ids:
            attend = next(
                (
                    attend
                    for attend in _application_attends.values()
                    if attend["application_id"] == call_id
                    and attend["staff_id"] == staff_id
                ),
                None,
            )
            if not attend:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        f"El laborante con id {staff_id} no está invitado "
                        f"a la convocatoria {call_id}."
                    ),
                )
            if attend["attend_date"] is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"El laborante con id {staff_id} no confirmó su "
                        "disponibilidad para esta convocatoria."
                    ),
                )
            attend["approved"] = True

        return ApplicationCallAssignResponse(
            id_application=call_id,
            assigned_staff_ids=list(staff_ids),
        )

    def list_my_attends(self) -> list[ApplicationAttendResponse]:
        """Lista las invitaciones de asistencia para el laborante autenticado.

        MAQUETA: sin el vínculo token → student_staff no se puede filtrar por
        laborante, por lo que devuelve todos los registros pendientes de confirmar.

        Returns:
            list[ApplicationAttendResponse]: Asistentes sin confirmar (attend_date = None).
        """
        pending = sorted(
            (
                attend
                for attend in _application_attends.values()
                if attend["attend_date"] is None
            ),
            key=lambda attend: attend["id_attend"],
        )
        return [self._build_attend(attend) for attend in pending]
