"""renombrar activity_payment a activity_hourly_payment

Revision ID: 95990bd5f006
Revises: a0b44b502ab6
Create Date: 2026-11-13 19:10:18.875931

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "95990bd5f006"
down_revision: str | Sequence[str] | None = "a0b44b502ab6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Renombra la columna activity_payment y su check constraint."""
    op.alter_column(
        "activities", "activity_payment", new_column_name="activity_hourly_payment"
    )
    op.execute(
        "ALTER TABLE activities RENAME CONSTRAINT "
        "ck_activities_activity_payment_non_negative "
        "TO ck_activities_activity_hourly_payment_non_negative"
    )


def downgrade() -> None:
    """Revierte el renombre de la columna y su check constraint."""
    op.execute(
        "ALTER TABLE activities RENAME CONSTRAINT "
        "ck_activities_activity_hourly_payment_non_negative "
        "TO ck_activities_activity_payment_non_negative"
    )
    op.alter_column(
        "activities", "activity_hourly_payment", new_column_name="activity_payment"
    )
