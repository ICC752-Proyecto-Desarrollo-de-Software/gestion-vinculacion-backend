"""Servicio de lógica de negocio para el módulo student_staff."""

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.schemas.auth_schema import FirebaseUserSchema
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)
from app.modules.student_staff.repositories import student_staff_repository
from app.modules.student_staff.schemas.student_staff_schema import (
    DegreeInfo,
    StaffProfileCreate,
    StaffProfileResponse,
    StaffProfileStatus,
    StaffStatusUpdate,
)


class StaffService:
    """Servicio de negocio para la gestión de laborantes."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _build_degree_info(self, degree: Degree | None) -> DegreeInfo | None:
        """Construye el DTO DegreeInfo a partir del modelo Degree."""
        if not degree:
            return None
        return DegreeInfo(
            id_degree=degree.id_degree,
            degree_name=degree.degree_name,
            faculty_name=degree.faculty.faculty_name if degree.faculty else None,
            faculty_alias=degree.faculty.faculty_alias if degree.faculty else None,
        )

    def _build_response(
        self,
        staff: StudentStaff | None,
        fallback_email: str,
        fallback_name: str | None = None,
    ) -> StaffProfileResponse:
        """Construye el schema de respuesta StaffProfileResponse."""
        if not staff:
            return StaffProfileResponse(
                user_email=fallback_email,
                user_name=fallback_name,
                status=StaffProfileStatus.WITHOUT_PROFILE,
            )

        return StaffProfileResponse(
            id_staff=staff.id_staff,
            user_email=staff.user.user_email if staff.user else fallback_email,
            user_name=staff.user.user_name if staff.user else fallback_name,
            user_lastname=staff.user.user_lastname if staff.user else None,
            user_phone=staff.user.user_phone if staff.user else None,
            status=StaffProfileStatus(staff.staff_status.value),
            rut=staff.staff_rut,
            birth_date=staff.staff_birth_date,
            enrollment_number=staff.staff_enrollment_number,
            degree=self._build_degree_info(staff.degree),
        )

    async def get_my_profile(
        self, firebase_user: FirebaseUserSchema
    ) -> StaffProfileResponse:
        """Obtiene el perfil y estado del laborante autenticado.

        Args:
            firebase_user (FirebaseUserSchema): Usuario autenticado vía token.

        Returns:
            StaffProfileResponse: Perfil del laborante o status 'sin_perfil'.
        """
        staff = await student_staff_repository.get_staff_by_email(
            self.session, firebase_user.email
        )
        if staff:
            return self._build_response(staff, firebase_user.email, firebase_user.name)

        db_user = await student_staff_repository.get_user_by_email(
            self.session, firebase_user.email
        )
        if db_user:
            return StaffProfileResponse(
                user_email=db_user.user_email,
                user_name=db_user.user_name,
                user_lastname=db_user.user_lastname,
                user_phone=db_user.user_phone,
                status=StaffProfileStatus.WITHOUT_PROFILE,
            )

        return self._build_response(staff, firebase_user.email, firebase_user.name)

    async def create_profile(
        self, firebase_user: FirebaseUserSchema, data: StaffProfileCreate
    ) -> StaffProfileResponse:
        """Crea el perfil de laborante en PostgreSQL.

        Args:
            firebase_user (FirebaseUserSchema): Usuario autenticado vía token.
            data (StaffProfileCreate): Datos del formulario de perfil.

        Returns:
            StaffProfileResponse: Perfil creado en estado pendiente.

        Raises:
            HTTPException: 404 si la carrera no existe; 409 si ya está registrado.
        """
        # 1. Validar que la carrera exista
        degree = await student_staff_repository.get_degree_by_id(
            self.session, data.id_degree
        )
        if not degree:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La carrera con id {data.id_degree} no existe en el sistema.",
            )

        # 2. Validar que el usuario no tenga ya un perfil registrado
        existing_staff = await student_staff_repository.get_staff_by_email(
            self.session, firebase_user.email
        )
        if existing_staff:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="El usuario ya tiene un perfil de laborante registrado.",
            )

        # 3. Validar unicidad de RUT y matrícula
        if await student_staff_repository.get_staff_by_rut(self.session, data.rut):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El RUT {data.rut} ya se encuentra registrado.",
            )

        if await student_staff_repository.get_staff_by_enrollment(
            self.session, data.enrollment_number
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"La matrícula {data.enrollment_number} ya se encuentra registrada.",
            )

        # 4. Obtener o crear el registro en la tabla users
        user = await student_staff_repository.get_user_by_email(
            self.session, firebase_user.email
        )
        if not user:
            role = await student_staff_repository.get_role_by_type(
                self.session, "laborante"
            )
            role_id = role.id_role if role else 2

            name_parts = (firebase_user.name or "Estudiante Laborante").split(
                maxsplit=1
            )
            first_name = name_parts[0]
            last_name = name_parts[1] if len(name_parts) > 1 else "Laborante"

            user = await student_staff_repository.create_staff_user(
                session=self.session,
                email=firebase_user.email,
                name=first_name,
                lastname=last_name,
                phone=data.phone,
                role_id=role_id,
            )
        elif data.phone and not user.user_phone:
            user.user_phone = data.phone

        # 5. Crear el registro de StudentStaff
        new_staff = StudentStaff(
            staff_id_user=user.id_user,
            staff_rut=data.rut,
            staff_birth_date=data.birth_date,
            staff_enrollment_number=data.enrollment_number,
            staff_status=StaffStatus.PENDING,
            staff_id_degree=data.id_degree,
        )
        staff = await student_staff_repository.create_staff_profile(
            self.session, new_staff
        )
        staff.user = user
        staff.degree = degree

        await self.session.commit()
        return self._build_response(staff, firebase_user.email, firebase_user.name)

    async def update_status(
        self, staff_id: int, status_update: StaffStatusUpdate
    ) -> StaffProfileResponse:
        """Actualiza el estado de aprobación de un laborante (aprobado/rechazado/pendiente).

        Args:
            staff_id (int): Identificador del laborante.
            status_update (StaffStatusUpdate): Nuevo estado solicitado.

        Returns:
            StaffProfileResponse: Perfil con el estado actualizado.

        Raises:
            HTTPException: 400 si el estado es inválido; 404 si el laborante no existe.
        """
        if status_update.status == StaffProfileStatus.WITHOUT_PROFILE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se puede asignar el estado 'sin_perfil' a un laborante registrado.",
            )

        staff = await student_staff_repository.get_staff_by_id(self.session, staff_id)
        if not staff:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No se encontró el laborante con id {staff_id}.",
            )

        new_status = StaffStatus(status_update.status.value)
        updated_staff = await student_staff_repository.update_staff_status(
            self.session, staff, new_status
        )
        await self.session.commit()

        email = (
            updated_staff.user.user_email if updated_staff.user else "desconocido@ufro.cl"
        )
        return self._build_response(updated_staff, email)
