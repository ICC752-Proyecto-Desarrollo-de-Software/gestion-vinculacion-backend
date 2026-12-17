"""Servicio de lógica de negocio para la gestión de asistencia y horas trabajadas.

Controla las validaciones de negocio del ciclo de vida de la actividad, la verificación
de asignaciones de laborantes, el cálculo dinámico de horas trabajadas y la persistencia
atómica con control transaccional explícito (commit / rollback).
"""

from typing import Any

from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.activities.models.activity_model import Activity, ActivityStatus
from app.modules.activities.repositories import attendance_repository
from app.modules.activities.schemas.attendance_schema import (
    ActivityAttendanceBatchUpdateRequest,
    ActivityAttendanceBatchUpdateResponse,
    ActivityAttendanceListResponse,
    AttendanceItemUpdate,
    AttendanceRecordResponse,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff


class AttendanceService:
    """Orquesta las reglas de negocio y transacciones para la asistencia de actividades."""

    def __init__(self, db: AsyncSession) -> None:
        """Inicializa el servicio con la sesión activa de base de datos.

        Args:
            db (AsyncSession): Sesión asíncrona de base de datos.
        """
        self.session = db

    @staticmethod
    def compute_activity_duration_hours(activity: Activity) -> float:
        """Calcula la duración en horas de una actividad redondeada a dos decimales.

        Args:
            activity (Activity): Entidad de la actividad con fechas de inicio y fin.

        Returns:
            float: Duración total en horas redondeada a 2 decimales.
        """
        seconds = (
            activity.activity_end_datetime - activity.activity_start_datetime
        ).total_seconds()
        return round(seconds / 3600.0, 2)

    @classmethod
    def _build_record_response(
        cls, rec: ActivityStaff, duration_hours: float
    ) -> AttendanceRecordResponse:
        """Construye un AttendanceRecordResponse a partir de una entidad ActivityStaff.

        Args:
            rec (ActivityStaff): Participación con student_staff y user cargados.
            duration_hours (float): Duración de la actividad en horas.

        Returns:
            AttendanceRecordResponse: DTO estructurado con horas calculadas.
        """
        staff = rec.student_staff
        user = staff.user if staff else None
        staff_name = ""
        if user:
            staff_name = f"{user.user_name or ''} {user.user_lastname or ''}".strip()

        hours = duration_hours if rec.act_staff_attended is True else 0.0

        return AttendanceRecordResponse(
            id_staff=rec.act_staff_id_staff,
            staff_name=staff_name or "Desconocido",
            staff_lastname=user.user_lastname if user else None,
            staff_email=user.user_email if user else "desconocido@ufro.cl",
            staff_rut=staff.staff_rut if staff else None,
            attended=rec.act_staff_attended,
            attendance_at=rec.act_staff_attendance_at,
            hours_worked=hours,
            worked_hours=hours,
        )

    @staticmethod
    def _validate_activity(
        activity: Activity | None,
        activity_id: str,
        check_cancelled: bool = True,
    ) -> None:
        """Valida que la actividad exista y opcionalmente que no esté cancelada.

        Args:
            activity (Activity | None): Entidad de la actividad obtenida de base de datos.
            activity_id (str): Identificador único de la actividad.
            check_cancelled (bool, optional): Indica si validar el estado CANCELLED. Defaults to True.

        Raises:
            HTTPException: 404 si la actividad es None.
            HTTPException: 400 si check_cancelled es True y la actividad está cancelada.
        """
        if activity is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Actividad con ID '{activity_id}' no encontrada",
            )
        if check_cancelled and activity.activity_status == ActivityStatus.CANCELLED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se puede registrar asistencia en una actividad cancelada",
            )

    @staticmethod
    def _validate_staff_assignments(
        assigned_ids: set[int],
        items: list[AttendanceItemUpdate] | list[dict[str, Any]],
    ) -> None:
        """Valida que todos los laborantes del lote pertenezcan a la actividad.

        Args:
            assigned_ids (set[int]): Conjunto de IDs de laborantes formalmente asignados.
            items (list[AttendanceItemUpdate] | list[dict[str, Any]]): Lote de actualizaciones.

        Raises:
            HTTPException: 400 si algún laborante no está asignado a la actividad.
        """
        for item in items:
            id_staff = item.id_staff if hasattr(item, "id_staff") else item["id_staff"]
            if id_staff not in assigned_ids:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El laborante con ID {id_staff} no está asignado a esta actividad",
                )

    @classmethod
    def _build_attendance_summary(
        cls, activity: Activity, assigned_staff: list[ActivityStaff]
    ) -> tuple[list[AttendanceRecordResponse], int, int, float]:
        """Calcula la duración, métricas de asistencia y mapea los registros a DTOs.

        Args:
            activity (Activity): Entidad de la actividad con fechas de inicio y fin.
            assigned_staff (list[ActivityStaff]): Lista de participaciones de laborantes.

        Returns:
            tuple[list[AttendanceRecordResponse], int, int, float]:
                Tupla de (records, total_assigned, total_attended, duration_hours).
        """
        duration_hours = cls.compute_activity_duration_hours(activity)
        records = [
            cls._build_record_response(r, duration_hours) for r in assigned_staff
        ]
        total_assigned = len(assigned_staff)
        total_attended = sum(1 for r in assigned_staff if r.act_staff_attended is True)
        return records, total_assigned, total_attended, duration_hours

    async def get_attendance(self, activity_id: str) -> ActivityAttendanceListResponse:
        """Obtiene la lista de asistencia y métricas consolidadas de una actividad.

        Args:
            activity_id (str): Identificador único de la actividad.

        Returns:
            ActivityAttendanceListResponse: Resumen con duración, totales y lista de laborantes.

        Raises:
            HTTPException: 404 si la actividad no existe en la base de datos.
        """
        activity = await attendance_repository.get_activity_by_id(
            self.session, activity_id
        )
        self._validate_activity(activity, activity_id, check_cancelled=False)

        assigned_staff = await attendance_repository.get_activity_staff_list(
            self.session, activity_id
        )
        records, total_assigned, total_attended, duration_hours = (
            self._build_attendance_summary(activity, assigned_staff)
        )

        return ActivityAttendanceListResponse(
            id_activity=activity.id_activity,
            total_assigned=total_assigned,
            total_attended=total_attended,
            activity_duration_hours=duration_hours,
            staff=records,
            items=records,
        )

    async def _commit_attendance_batch(
        self,
        activity_id: str,
        assigned_staff: list[ActivityStaff],
        items: list[AttendanceItemUpdate] | list[dict[str, Any]],
    ) -> list[ActivityStaff]:
        """Aplica las actualizaciones de asistencia y ejecuta el commit transaccional.

        Args:
            activity_id (str): Identificador de la actividad para logs de error.
            assigned_staff (list[ActivityStaff]): Participaciones de laborantes asignados.
            items (list[AttendanceItemUpdate] | list[dict[str, Any]]): Lote a aplicar.

        Returns:
            list[ActivityStaff]: Colección de participaciones actualizadas.

        Raises:
            HTTPException: 500 si falla la persistencia transaccional tras rollback.
        """
        try:
            updated_staff = attendance_repository.apply_attendance_updates(
                assigned_staff, items
            )
            await self.session.commit()
            return updated_staff
        except HTTPException:
            await self.session.rollback()
            raise
        except Exception as exc:
            await self.session.rollback()
            logger.error(
                f"Error al actualizar asistencia para la actividad {activity_id}: {exc}"
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Error interno al actualizar la asistencia",
            ) from exc

    @classmethod
    def _build_batch_response(
        cls,
        activity: Activity,
        assigned_staff: list[ActivityStaff],
        updated_staff: list[ActivityStaff],
    ) -> ActivityAttendanceBatchUpdateResponse:
        """Construye el DTO de respuesta consolidada para la actualización por lote.

        Args:
            activity (Activity): Entidad de la actividad con fechas de inicio y término.
            assigned_staff (list[ActivityStaff]): Colección de todas las participaciones.
            updated_staff (list[ActivityStaff]): Colección de participaciones modificadas.

        Returns:
            ActivityAttendanceBatchUpdateResponse: Respuesta consolidada.
        """
        records, total_assigned, total_attended, duration_hours = (
            cls._build_attendance_summary(activity, assigned_staff)
        )
        updated_records = [
            cls._build_record_response(r, duration_hours) for r in updated_staff
        ]
        return ActivityAttendanceBatchUpdateResponse(
            updated_count=len(updated_staff),
            items=updated_records,
            id_activity=activity.id_activity,
            total_assigned=total_assigned,
            total_attended=total_attended,
            activity_duration_hours=duration_hours,
            staff=records,
        )

    async def update_attendance(
        self,
        activity_id: str,
        updates: ActivityAttendanceBatchUpdateRequest | list[AttendanceItemUpdate],
    ) -> ActivityAttendanceBatchUpdateResponse:
        """Actualiza atómicamente la asistencia de un conjunto de laborantes asignados.

        Args:
            activity_id (str): Identificador de la actividad.
            updates (ActivityAttendanceBatchUpdateRequest | list[AttendanceItemUpdate]): Lote de actualizaciones.

        Returns:
            ActivityAttendanceBatchUpdateResponse: Resultado de la actualización con registros modificados.

        Raises:
            HTTPException: 404 si la actividad no existe.
            HTTPException: 400 si la lista está vacía, la actividad está cancelada o un laborante no está asignado.
            HTTPException: 500 si ocurre un fallo inesperado de base de datos tras rollback.
        """
        items = (
            updates.items
            if isinstance(updates, ActivityAttendanceBatchUpdateRequest)
            else updates
        )
        if not items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La lista de actualizaciones de asistencia no puede estar vacía",
            )

        activity = await attendance_repository.get_activity_by_id(
            self.session, activity_id
        )
        self._validate_activity(activity, activity_id)

        assigned_staff = await attendance_repository.get_activity_staff_list(
            self.session, activity_id
        )
        assigned_ids = {r.act_staff_id_staff for r in assigned_staff}
        self._validate_staff_assignments(assigned_ids, items)

        updated_staff = await self._commit_attendance_batch(
            activity_id, assigned_staff, items
        )
        return self._build_batch_response(activity, assigned_staff, updated_staff)
