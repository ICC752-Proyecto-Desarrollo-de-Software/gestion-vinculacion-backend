import asyncio
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date

import firebase_admin
from firebase_admin import auth, credentials
from sqlalchemy import select

from app.auth.models.role_model import Role
from app.auth.models.user_model import User
from app.core.database.session import SessionLocal
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty
from app.modules.student_staff.models.student_staff_model import (
    StaffStatus,
    StudentStaff,
)

# Permite ejecutar el script directamente sin errores de importación del paquete "app"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def _fetch_firebase_token(exchange_url: str, payload: bytes) -> dict:
    """Función síncrona auxiliar para evitar bloqueos en funciones async."""
    req = urllib.request.Request(
        exchange_url,
        data=payload,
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
    """Puebla la base de datos PostgreSQL local y genera un token."""
    async with SessionLocal() as session:
        stmt_role = select(Role).where(Role.role_type == "laborante")
        res_role = await session.execute(stmt_role)
        role = res_role.scalars().first()

        if not role:
            print("❌ ERROR: El rol 'laborante' no existe en la BD. Ejecuta primero:")
            print("   docker compose run --rm api python scripts/seed_roles.py")
            return None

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
            print(f"✅ Usuario {email} registrado en PostgreSQL (ID {user.id_user}).")
        else:
            print(f"ℹ️ Usuario {email} ya existe en PostgreSQL.")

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

        stmt_staff = select(StudentStaff).where(
            StudentStaff.staff_id_user == user.id_user
        )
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
            print("✅ Registro de laborante (student_staff) vinculado.")
        else:
            print("ℹ️ Registro de laborante (student_staff) ya existía.")

        await session.commit()

    possible_paths = [
        "firebase-adminsdk.json",
        "/app/firebase-adminsdk.json",
        os.path.join(os.path.dirname(__file__), "..", "firebase-adminsdk.json"),
    ]

    cred_path = next((p for p in possible_paths if os.path.exists(p)), None)

    if not cred_path:
        print("❌ ERROR: No se encontró el archivo firebase-adminsdk.json.")
        return None

    try:
        if not firebase_admin._apps:
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)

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
            print(f"✅ Usuario creado en Firebase Auth con UID: {uid}")

        custom_token_bytes = auth.create_custom_token(
            uid, developer_claims={"email": email}
        )
        custom_token = (
            custom_token_bytes.decode("utf-8")
            if isinstance(custom_token_bytes, bytes)
            else custom_token_bytes
        )

        endpoint_prefix = base64.b64decode(
            "aHR0cHM6Ly9pZGVudGl0eXRvb2xraXQuZ29vZ2xlYXBpcy5jb20vdjEvYWNjb3VudHM6c2lnbkluV2l0aEN1c3RvbVRva2VuP2tleT0="
        ).decode("utf-8")
        exchange_url = f"{endpoint_prefix}{api_key}"
        payload = json.dumps({"token": custom_token, "returnSecureToken": True}).encode(
            "utf-8"
        )

        res_data = await asyncio.to_thread(_fetch_firebase_token, exchange_url, payload)
        id_token = res_data.get("idToken")

        print("\n" + "=" * 60)
        print("🎉 ID TOKEN REAL DE FIREBASE GENERADO CON ÉXITO:")
        print("=" * 60)
        print(id_token)
        print("=" * 60 + "\n")

        return id_token

    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8")
        print(f"❌ Error al canjear el token con la API de Firebase: {err_msg}")
        return None
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ Error en el flujo de Firebase: {e}")
        return None


if __name__ == "__main__":
    api_key_env = os.getenv("FIREBASE_WEB_API_KEY")
    if not api_key_env and len(sys.argv) > 1:
        api_key_env = sys.argv[1]

    if not api_key_env:
        print(
            "❌ Debes proporcionar tu FIREBASE_WEB_API_KEY mediante variable de entorno o argumento."
        )
        sys.exit(1)

    asyncio.run(seed_laborante_and_get_real_token(api_key=api_key_env))
