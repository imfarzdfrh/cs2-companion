"""Phase 02.2: shared inventory provider limiter state.

Adds only the ``inventory_provider_limiter`` table — one row holding the
provider-wide daily request budget, 429 cooldown and pacing schedule
shared by every backend worker/replica using this database (see
``app/services/steam/provider_limiter.py``).

The application's runtime user needs ``CREATE TABLE`` when this migration
runs at deploy time (the shipped image runs ``alembic upgrade head`` as
the app user before uvicorn); afterwards the app needs only ordinary DML
on the table. The limiter never issues DDL at runtime — if this table is
missing the limiter fails closed instead of creating it.

Downgrade drops the table (limiter state resets: budget/cooldown/pacing).
That is a disposable-databases-only operation; production rollback is
leaving the provider disabled (both flags off), which needs no schema
change.
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "inventory_provider_limiter",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.Column("cooldown_until", sa.Float(), nullable=False),
        sa.Column("strikes", sa.Integer(), nullable=False),
        sa.Column("next_pace_at", sa.Float(), nullable=False),
    )


def downgrade():
    op.drop_table("inventory_provider_limiter")
