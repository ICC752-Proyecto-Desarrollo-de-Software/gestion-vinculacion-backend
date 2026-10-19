#!/usr/bin/env python3
"""Script simple para precargar un coordinador en PostgreSQL.

Es idempotente y toma el correo desde el primer argumento o usa el por defecto.

Ejemplos de uso:
    docker compose run --rm api python scripts/seed_coordinator.py
    docker compose run --rm api python scripts/seed_coordinator.py mi.correo@ufrontera.cl
"""

import asyncio
import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from sqlalchemy import select

from app.auth.models.coordinator_model import Coordinator
from app.auth.models.role_model import Role
from app.auth.models.user_model import User
from app.core.database.session import SessionLocal

# ==============================================================================
# CONFIGURACIÓN POR DEFECTO (Modificable según necesidad)
# ==============================================================================
DEFAULT_COORDINATOR = {
    "user_email": "coordinador@ufrontera.cl",
    "user_name": "Coordinador",
    "user_lastname": "Sistema",
    "user_phone": "+56912345678",
}


async def seed_coordinator(email: str | None = None):
    """Crea o verifica el coordinador en la base de datos."""
    target_email = email or (
        sys.argv[1] if len(sys.argv) > 1 else DEFAULT_COORDINATOR["user_email"]
    )

    async with SessionLocal() as session:
        # 1. Asegurar rol de coordinador
        role = await session.scalar(select(Role).where(Role.role_type == "coordinador"))
        if not role:
            role = Role(
                id_role=1,
                role_type="coordinador",
                role_privileges={"access": "coordinacion"},
            )
            session.add(role)
            await session.flush()

        # 2. Asegurar usuario
        user = await session.scalar(select(User).where(User.user_email == target_email))
        if not user:
            user = User(
                user_email=target_email,
                user_name=DEFAULT_COORDINATOR["user_name"],
                user_lastname=DEFAULT_COORDINATOR["user_lastname"],
                user_phone=DEFAULT_COORDINATOR["user_phone"],
                user_id_role=role.id_role,
            )
            session.add(user)
            await session.flush()
            print(f"[OK] Usuario '{target_email}' creado.")
        else:
            print(f"[INFO] Usuario '{target_email}' ya existe.")

        # 3. Asegurar extensión de coordinador
        coordinator = await session.scalar(
            select(Coordinator).where(Coordinator.coordinador_id_user == user.id_user)
        )
        if not coordinator:
            coordinator = Coordinator(
                id_coordinador=user.id_user,
                coordinador_id_user=user.id_user,
            )
            session.add(coordinator)
            print(f"[OK] Perfil de coordinador asignado a '{target_email}'.")
        else:
            print(f"[INFO] Perfil de coordinador ya existente para '{target_email}'.")

        await session.commit()
    print(f"\nCoordinador listo: {target_email}")


if __name__ == "__main__":
    asyncio.run(seed_coordinator())
