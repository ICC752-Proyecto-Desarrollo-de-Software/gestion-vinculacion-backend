"""Registro central de modelos ORM (SQLAlchemy)

Importa el paquete `models` de cada módulo para que todas las tablas queden registradas en `Base.metadata`.
Sin este registro, Alembic autogenerate propondría eliminar tablas no importadas y los `relationship` declarados como string no podrían resolverse.

Consumidores:
- `app/main.py`: asegura que los mappers se resuelvan en tiempo de ejecución.
- `alembic/env.py`: usa `Base.metadata` como `target_metadata`.
- `tests/conftest.py`: crea el esquema de pruebas.

Los consumidores deben importar `Base` desde este módulo (`from app.models import Base`) y no desde `app.core.database.base`, para garantizar que la metadata esté completa.

Al crear un módulo con modelos, agregar aquí el import de su paquete `models` (nunca archivos `*_model.py` sueltos):
primero `app.auth.models` y luego `app.modules.<modulo>.models` en orden alfabético, cada uno con `# noqa: F401`.
"""

from app.core.database.base import Base

# isort: split
import app.auth.models
import app.modules.activities.models
import app.modules.application_call.models
import app.modules.certificates.models
import app.modules.student_staff.models  # noqa: F401

__all__ = ["Base"]
