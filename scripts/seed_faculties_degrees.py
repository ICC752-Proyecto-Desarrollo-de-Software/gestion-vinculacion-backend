#!/usr/bin/env python3
"""Script para precargar las facultades y carreras de la universidad en PostgreSQL.

Es idempotente: si la facultad o carrera ya existe, no hace nada; si no existe, la inserta.
Para agregar o modificar facultades o carreras, simplemente edita la lista `DEFAULT_FACULTIES`.

Fuente de las carreras: https://admision.ufro.cl/

Ejemplo de uso:
    docker compose run --rm api python scripts/seed_faculties_degrees.py
"""

import asyncio
import os
import sys

# Asegurar importación de los paquetes del proyecto
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from sqlalchemy import select

import app.models  # noqa: F401  # Registra todos los modelos para resolver los mappers
from app.core.database.session import SessionLocal
from app.modules.student_staff.models.degree_model import Degree
from app.modules.student_staff.models.faculty_model import Faculty

# ==============================================================================
# CONFIGURACIÓN DE FACULTADES Y CARRERAS (Modificable según la oferta académica)
# ==============================================================================
DEFAULT_FACULTIES = [
    {
        "faculty_name": "Facultad de Ciencias Agropecuarias y Medioambiente",
        "faculty_alias": "FCAM",
        "degrees": [
            "Agronomía",
            "Biotecnología",
            "Ingeniería en Recursos Naturales",
            "Medicina Veterinaria",
        ],
    },
    {
        "faculty_name": "Facultad de Ciencias Jurídicas y Empresariales",
        "faculty_alias": "FCJE",
        "degrees": [
            "Contador Público y Auditor",
            "Derecho",
            "Ingeniería Comercial",
        ],
    },
    {
        "faculty_name": "Facultad de Educación, Ciencias Sociales y Humanidades",
        "faculty_alias": "FECH",
        "degrees": [
            "Bachillerato en Ciencias Sociales",
            "Pedagogía en Castellano y Comunicación",
            "Pedagogía en Ciencias mención Biología, Química o Física",
            "Pedagogía en Educación Diferencial",
            "Pedagogía en Educación Física, Deportes y Recreación",
            "Pedagogía en Historia, Geografía y Educación Cívica",
            "Pedagogía en Inglés",
            "Pedagogía en Matemática",
            "Periodismo",
            "Psicología",
            "Sociología",
            "Trabajo Social",
        ],
    },
    {
        "faculty_name": "Facultad de Ingeniería y Ciencias",
        "faculty_alias": "FICA",
        "degrees": [
            "Bioquímica",
            "Ingeniería Civil",
            "Ingeniería Civil Ambiental",
            "Ingeniería Civil en Biotecnología",
            "Ingeniería Civil Eléctrica",
            "Ingeniería Civil Electrónica",
            "Ingeniería Civil Física",
            "Ingeniería Civil Industrial",
            "Ingeniería Civil Informática",
            "Ingeniería Civil Matemática",
            "Ingeniería Civil Mecánica",
            "Ingeniería Civil Química",
            "Ingeniería Civil Telemática",
            "Ingeniería en Construcción",
            "Ingeniería Informática",
            "Plan Común Ingeniería Civil",
        ],
    },
    {
        "faculty_name": "Facultad de Medicina",
        "faculty_alias": "FACMED",
        "degrees": [
            "Enfermería",
            "Fonoaudiología",
            "Kinesiología",
            "Medicina",
            "Nutrición y Dietética",
            "Obstetricia y Puericultura",
            "Química y Farmacia",
            "Tecnología Médica",
            "Terapia Ocupacional",
        ],
    },
    {
        "faculty_name": "Facultad de Odontología",
        "faculty_alias": "FODO",
        "degrees": [
            "Odontología",
        ],
    },
]


async def seed_faculties_degrees():
    """Verifica e inserta las facultades y sus carreras si no existen."""
    async with SessionLocal() as session:
        for f in DEFAULT_FACULTIES:
            # 1. Asegurar facultad
            faculty = await session.scalar(
                select(Faculty).where(Faculty.faculty_name == f["faculty_name"])
            )
            if not faculty:
                faculty = Faculty(
                    faculty_name=f["faculty_name"],
                    faculty_alias=f["faculty_alias"],
                )
                session.add(faculty)
                await session.flush()
                print(f"[OK] Facultad '{f['faculty_alias']}' creada.")
            else:
                print(f"[INFO] Facultad '{f['faculty_alias']}' ya existe.")

            # 2. Asegurar carreras de la facultad
            for degree_name in f["degrees"]:
                existing = await session.scalar(
                    select(Degree).where(Degree.degree_name == degree_name)
                )
                if not existing:
                    session.add(
                        Degree(
                            degree_name=degree_name,
                            degree_id_faculty=faculty.id_faculty,
                        )
                    )
                    print(f"[OK] Carrera '{degree_name}' creada.")
                else:
                    print(f"[INFO] Carrera '{degree_name}' ya existe.")

        await session.commit()
    print("\nPrecarga de facultades y carreras finalizada exitosamente.")


if __name__ == "__main__":
    asyncio.run(seed_faculties_degrees())
