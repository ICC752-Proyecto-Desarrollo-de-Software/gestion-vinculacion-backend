"""Pruebas de aislamiento en la importación de módulos del sistema.

Verifica que cada módulo principal del backend pueda importarse en un subproceso aislado
sin incurrir en dependencias circulares o efectos colaterales indeseados.
"""

import subprocess
import sys
from pathlib import Path

import pytest

MODULES = [
    "app.auth",
    "app.modules.activities",
    "app.modules.application_call",
    "app.modules.certificates",
    "app.modules.student_staff",
    "app.shared.calendar",
    "app.shared.document_generation",
    "app.shared.notifications",
    "app.shared.notifications.schemas.notification_schema",
    "app.main",
]


@pytest.mark.parametrize("module", MODULES)
def test_module_imports_in_isolation(module: str) -> None:
    """Valida que cada módulo cargue de manera autónoma en un nuevo subproceso sin dependencias circulares."""
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        cwd=Path(__file__).resolve().parent.parent,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
