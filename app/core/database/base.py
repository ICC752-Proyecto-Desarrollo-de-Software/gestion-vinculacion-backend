from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase

# Convención de nombres para índices y constraints (recomendada por Alembic).
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(AsyncAttrs, DeclarativeBase):
    """Clase base para los modelos ORM de SQLAlchemy.

    Esta clase proporciona la funcionalidad básica para los modelos de la base de datos,
    incluyendo la convención de nombres para índices y constraints.

    Los modelos ORM deben heredar de esta clase para registrar automáticamente la metadata y aplicar la convención de nombres.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
