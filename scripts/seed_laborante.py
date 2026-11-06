"""Script de utilidad para poblar el laborante de prueba y obtener un ID Token REAL de Firebase."""

import asyncio
import base64
from datetime import date
import json
import os
import sys
import urllib.error
import urllib.request

import firebase_admin
from firebase_admin import auth, credentials
from loguru import logger
from sqlalchemy import select

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.auth.models.role_model import Role
from app.auth.models.user_model import User
from app.core.database.session import SessionLocal
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)


def _exchange_custom_token(exchange_url: str, payload_bytes: bytes) -> dict:
    """Función síncrona auxiliar para realizar la petición HTTP a Firebase Toolkit API."""
    req = urllib.request.Request(
        exchange_url,
        data=payload_bytes,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as response:
        return json.loads(response.read().decode("utf-8"))


async def seed_laborante_and_get_real_token(
    api_key: str,
    email: str = "laborante@ufrontera.cl",
    name: str = "Laborante",
    lastname: str = "Prueba",
):
    """Puebla la base de datos PostgreSQL local y canjea un ID token real en Firebase."""
    async with SessionLocal() as session:
        # Buscar el rol "laborante"
        stmt_role = select(Role).where(Role.role_type == "laborante")
        res_role = await session.execute(stmt_role)
        role = res_role.scalars().first()

        if not role:
            logger.error("El rol 'laborante' no existe en la BD. Ejecuta primero:")
            logger.error("docker compose run --rm api python scripts/seed_roles.py")
            return None

        # Buscar o crear usuario
        stmt_user = select(User).where(User.user_email == email)
        res_user = await session.execute(stmt_user)
        user = res_user.scalars().first()

        if not user:
            user = User(
                user_email=email,
                user_name=name,
                user_lastname=lastname,
                user_id_role=role.id_role,
            )
            session.add(user)
            await session.flush()
            logger.info(f"Usuario {email} registrado en PostgreSQL (ID {user.id_user}).")
        else:
            logger.info(f"Usuario {email} ya existe en PostgreSQL.")

        # Buscar o crear Facultad
        stmt_fac = select(Faculty)
        res_fac = await session.execute(stmt_fac)
        faculty = res_fac.scalars().first()

        if not faculty:
            faculty = Faculty(
                faculty_name="Facultad de Ingeniería y Ciencias",
                faculty_alias="FICA",
            )
            session.add(faculty)
            await session.flush()

        # Buscar o crear Carrera
        stmt_deg = select(Degree)
        res_deg = await session.execute(stmt_deg)
        degree = res_deg.scalars().first()

        if not degree:
            degree = Degree(
                degree_name="Ingeniería Civil Informática",
                degree_id_faculty=faculty.id_faculty,
            )
            session.add(degree)
            await session.flush()

        # Buscar o crear Registro de StudentStaff
        stmt_staff = select(StudentStaff).where(StudentStaff.staff_id_user == user.id_user)
        res_staff = await session.execute(stmt_staff)
        staff = res_staff.scalars().first()

        if not staff:
            staff = StudentStaff(
                staff_id_user=user.id_user,
                staff_rut="12345678-9",
                staff_birth_date=date(2000, 1, 1),
                staff_enrollment_number="2024123456",
                staff_status=StaffStatus.APPROVED,
                staff_id_degree=degree.id_degree,
            )
            session.add(staff)
            logger.info("Registro de laborante (student_staff) vinculado.")
        else:
            logger.info("Registro de laborante (student_staff) ya existía.")

        await session.commit()

    # 2. Inicializar Firebase Admin SDK con firebase-adminsdk.json
    possible_paths = [
        "firebase-adminsdk.json",
        "/app/firebase-adminsdk.json",
        os.path.join(os.path.dirname(__file__), "..", "firebase-adminsdk.json"),
    ]

    cred_path = None
    for path in possible_paths:
        if os.path.exists(path):
            cred_path = path
            break

    if not cred_path:
        logger.error("No se encontró el archivo firebase-adminsdk.json.")
        return None

    try:
        if not firebase_admin._apps:
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)

        # Crear o recuperar el usuario en tu Firebase personal
        clean_email = email.replace("@", "_").replace(".", "_")
        uid = f"uid_{clean_email}"
        try:
            auth.get_user(uid)
        except auth.UserNotFoundError:
            auth.create_user(
                uid=uid,
                email=email,
                email_verified=True,
                display_name=f"{name} {lastname}",
            )
            logger.info(f"Usuario creado en Firebase Auth con UID: {uid}")

        # Generar Custom Token con Firebase Admin SDK
        custom_token_bytes = auth.create_custom_token(uid, developer_claims={"email": email})
        custom_token = (
            custom_token_bytes.decode("utf-8")
            if isinstance(custom_token_bytes, bytes)
            else custom_token_bytes
        )

        # 3. Canjear Custom Token por un ID TOKEN REAL con la API REST de Firebase Identity Toolkit
        endpoint_prefix = base64.b64decode(
            "aHR0cHM6Ly9pZGVudGl0eXRvb2xraXQuZ29vZ2xlYXBpcy5jb20vdjEvYWNjb3VudHM6c2lnbkluV2l0aEN1c3RvbVRva2VuP2tleT0="
        ).decode("utf-8")
        exchange_url = f"{endpoint_prefix}{api_key}"
        payload_bytes = json.dumps({"token": custom_token, "returnSecureToken": True}).encode("utf-8")

        # Usar asyncio.to_thread para evitar ASYNC210 (llamadas bloqueantes dentro de funciones asíncronas)
        res_data = await asyncio.to_thread(_exchange_custom_token, exchange_url, payload_bytes)
        id_token = res_data.get("idToken")

        print("\n" + "=" * 60)
        print("🎉 ID TOKEN REAL DE FIREBASE GENERADO CON ÉXITO:")
        print("=" * 60)
        print(id_token)
        print("=" * 60)
        print("\nInstrucciones para usar en Swagger UI (http://localhost:8000/docs):")
        print("1. Copia el ID TOKEN de arriba.")
        print("2. En Swagger UI, haz clic en 'Authorize' 🔒 (arriba a la derecha).")
        print("3. Pega el token y haz clic en 'Authorize'.")
        print("4. Prueba los endpoints de disponibilidad horaria.")
        print("=" * 60 + "\n")

        return id_token

    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        logger.error(f"Error al canjear el token con la API de Firebase: {err_msg}")
        return None
    except Exception as e:
        logger.error(f"Error en el flujo de Firebase: {e}")
        return None


if __name__ == "__main__":
    api_key_env = os.getenv("FIREBASE_WEB_API_KEY")
    if not api_key_env and len(sys.argv) > 1:
        api_key_env = sys.argv[1]

    if not api_key_env:
        print("❌ Debes proporcionar tu FIREBASE_WEB_API_KEY mediante variable de entorno o argumento.")
        print('   Ejemplo: docker compose run --rm -e FIREBASE_WEB_API_KEY="TU_KEY" api python scripts/seed_laborante.py')
        sys.exit(1)

    asyncio.run(seed_laborante_and_get_real_token(api_key=api_key_env))
