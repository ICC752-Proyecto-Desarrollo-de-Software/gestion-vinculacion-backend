"""Servicio de lógica de negocio para el módulo student_staff.

Estructurado con funciones y métodos privados de propósito único (Single Responsibility),
facilitando la lectura, mantenibilidad y pruebas unitarias.
"""

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models.user_model import User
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

    # --------------------------------------------------------------------------
    # Métodos privados de mapeo (DTO builders)
    # --------------------------------------------------------------------------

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

    def _build_profile_response(self, staff: StudentStaff) -> StaffProfileResponse:
        """Construye StaffProfileResponse a partir de una entidad StudentStaff persistida."""
        return StaffProfileResponse(
            id_staff=staff.id_staff,
            user_email=staff.user.user_email if staff.user else "desconocido@ufro.cl",
            user_name=staff.user.user_name if staff.user else None,
            user_lastname=staff.user.user_lastname if staff.user else None,
            user_phone=staff.user.user_phone if staff.user else None,
            status=StaffProfileStatus(staff.staff_status.value),
            rut=staff.staff_rut,
            birth_date=staff.staff_birth_date,
            enrollment_number=staff.staff_enrollment_number,
            degree=self._build_degree_info(staff.degree),
        )

    def _build_without_profile_response(
        self,
        email: str,
        name: str | None = None,
        lastname: str | None = None,
        phone: str | None = None,
    ) -> StaffProfileResponse:
        """Construye la respuesta para un usuario autenticado que aún no tiene perfil."""
        return StaffProfileResponse(
            user_email=email,
            user_name=name,
            user_lastname=lastname,
            user_phone=phone,
            status=StaffProfileStatus.WITHOUT_PROFILE,
        )

    # --------------------------------------------------------------------------
    # Métodos privados de validación
    # --------------------------------------------------------------------------

    async def _validate_degree_exists(self, degree_id: int) -> Degree:
        """Valida que la carrera exista en la base de datos."""
        degree = await student_staff_repository.get_degree_by_id(
            self.session, degree_id
        )
        if not degree:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"La carrera con id {degree_id} no existe en el sistema.",
            )
        return degree

    async def _validate_no_existing_profile(self, email: str) -> None:
        """Verifica que el usuario no tenga ya un perfil registrado."""
        existing_staff = await student_staff_repository.get_staff_by_email(
            self.session, email
        )
        if existing_staff:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="El usuario ya tiene un perfil de laborante registrado.",
            )

    async def _validate_unique_identifiers(
        self, rut: str, enrollment_number: str
    ) -> None:
        """Verifica que el RUT y la matrícula no estén previamente registrados."""
        if await student_staff_repository.get_staff_by_rut(self.session, rut):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El RUT {rut} ya se encuentra registrado.",
            )

        if await student_staff_repository.get_staff_by_enrollment(
            self.session, enrollment_number
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"La matrícula {enrollment_number} ya se encuentra registrada.",
            )

    def _validate_updatable_status(
        self, status_candidate: StaffProfileStatus
    ) -> StaffStatus:
        """Valida que el nuevo estado sea asignable por el coordinador (no 'sin_perfil')."""
        if status_candidate == StaffProfileStatus.WITHOUT_PROFILE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se puede asignar el estado 'sin_perfil' a un laborante registrado.",
            )
        return StaffStatus(status_candidate.value)

    async def _get_staff_or_404(self, staff_id: int) -> StudentStaff:
        """Obtiene un laborante por su ID o lanza 404 si no existe."""
        staff = await student_staff_repository.get_staff_by_id(self.session, staff_id)
        if not staff:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No se encontró el laborante con id {staff_id}.",
            )
        return staff

    async def _resolve_user(
        self, firebase_user: FirebaseUserSchema, phone: str | None
    ) -> User:
        """Obtiene el usuario persistido en users o lo crea con rol laborante si no existiera."""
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
                phone=phone,
                role_id=role_id,
            )
        elif phone and not user.user_phone:
            user.user_phone = phone

        return user

    # --------------------------------------------------------------------------
    # Métodos públicos (Orquestadores de caso de uso)
    # --------------------------------------------------------------------------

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
            return self._build_profile_response(staff)

        db_user = await student_staff_repository.get_user_by_email(
            self.session, firebase_user.email
        )
        if db_user:
            return self._build_without_profile_response(
                email=db_user.user_email,
                name=db_user.user_name,
                lastname=db_user.user_lastname,
                phone=db_user.user_phone,
            )

        return self._build_without_profile_response(
            email=firebase_user.email,
            name=firebase_user.name,
        )

    async def create_profile(
        self, firebase_user: FirebaseUserSchema, data: StaffProfileCreate
    ) -> StaffProfileResponse:
        """Crea el perfil de laborante en PostgreSQL coordinando validaciones atómicas.

        Args:
            firebase_user (FirebaseUserSchema): Usuario autenticado vía token.
            data (StaffProfileCreate): Datos del formulario de perfil.

        Returns:
            StaffProfileResponse: Perfil creado en estado pendiente.
        """
        degree = await self._validate_degree_exists(data.id_degree)
        await self._validate_no_existing_profile(firebase_user.email)
        await self._validate_unique_identifiers(data.rut, data.enrollment_number)

        user = await self._resolve_user(firebase_user, data.phone)

        new_staff = StudentStaff(
            staff_id_user=user.id_user,
            staff_rut=data.rut,
            staff_birth_date=data.birth_date,
            staff_enrollment_number=data.enrollment_number,
            staff_status=StaffStatus.PENDING,
            staff_id_degree=degree.id_degree,
        )
        staff = await student_staff_repository.create_staff_profile(
            self.session, new_staff
        )
        staff.user = user
        staff.degree = degree

        await self.session.commit()
        return self._build_profile_response(staff)

    async def update_status(
        self, staff_id: int, status_update: StaffStatusUpdate
    ) -> StaffProfileResponse:
        """Actualiza el estado de aprobación de un laborante coordinando validaciones atómicas.

        Args:
            staff_id (int): Identificador del laborante.
            status_update (StaffStatusUpdate): Nuevo estado solicitado.

        Returns:
            StaffProfileResponse: Perfil con el estado actualizado.
        """
        new_status = self._validate_updatable_status(status_update.status)
        staff = await self._get_staff_or_404(staff_id)

        updated_staff = await student_staff_repository.update_staff_status(
            self.session, staff, new_status
        )
        await self.session.commit()

        return self._build_profile_response(updated_staff)

    async def get_all_staff(
        self, statuses: list[StaffStatus] | None = None
    ) -> list[StaffProfileResponse]:
        """Obtiene la lista de todos los laborantes con filtrado opcional por estados.

        Args:
            statuses (list[StaffStatus] | None): Filtro opcional por uno o varios estados.

        Returns:
            list[StaffProfileResponse]: DTOs de perfil con datos de usuario y carrera.
        """
        staff_list = await student_staff_repository.get_all_staff(
            self.session, statuses=statuses
        )
        return [self._build_profile_response(staff) for staff in staff_list]

