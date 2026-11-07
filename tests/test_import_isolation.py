import subprocess
import sys
from pathlib import Path

import pytest

MODULES = [
    "app.modules.activities",
    "app.modules.application_call",
    "app.shared.document_generation",
    "app.shared.notifications",
    "app.shared.notifications.schemas.notification_schema",
    "app.main",
]


@pytest.mark.parametrize("module", MODULES)
def test_module_imports_in_isolation(module):
    """Cada módulo debe cargar solo, en un proceso nuevo, sin importación circular."""
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        cwd=Path(__file__).resolve().parent.parent,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
