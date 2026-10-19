#!/usr/bin/env python3
"""Script para precargar los roles básicos del sistema en PostgreSQL.

Es idempotente: si el rol ya existe, no hace nada; si no existe, lo inserta.
Para agregar o modificar roles, simplemente edita la lista `DEFAULT_ROLES`.

Ejemplo de uso:
    docker compose run --rm api python scripts/seed_roles.py
"""

import asyncio
import os
import sys

# Asegurar importación de los paquetes del proyecto
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from sqlalchemy import select

from app.auth.models.role_model import Role
from app.core.database.session import SessionLocal

# ==============================================================================
# CONFIGURACIÓN DE ROLES (Modificable según los roles requeridos)
# ==============================================================================
DEFAULT_ROLES = [
    {
        "id_role": 1,
        "role_type": "coordinador",
        "role_privileges": {"access": "coordinacion"},
    },
    {
        "id_role": 2,
        "role_type": "laborante",
        "role_privileges": {"access": "laborante"},
    },
    {
        "id_role": 3,
        "role_type": "administrador",
        "role_privileges": {"access": "admin"},
    },
]


async def seed_roles():
    """Verifica e inserta los roles configurados si no existen."""
    async with SessionLocal() as session:
        for r in DEFAULT_ROLES:
            existing = await session.scalar(
                select(Role).where(Role.role_type == r["role_type"])
            )
            if not existing:
                session.add(Role(**r))
                print(f"[OK] Rol '{r['role_type']}' creado.")
            else:
                print(f"[INFO] Rol '{r['role_type']}' ya existe.")

        await session.commit()
    print("\nPrecarga de roles finalizada exitosamente.")


if __name__ == "__main__":
    asyncio.run(seed_roles())
