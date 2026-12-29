"""Phase 03.1.1: market provider limiter + per-dataset refresh pacing.

This migration deliberately creates **only** what the pricing engine actually
uses:

- ``market_provider_limiter`` — one row per provider holding the shared fixed
  window counter, the monotonic cooldown deadline and the 429 strike counter.
  Shared by every dataset, currency, worker and replica that uses this
  database, because the provider quota is provider-wide.
- ``market_provider_pacing`` — one row per ``(provider, dataset)`` holding that
  dataset's next permitted refresh. Catalog and sales history pace
  independently; a catalog refresh must not block sales history.

Phase 03.1 also shipped ``market_items``, ``market_price_snapshots`` and
``market_sales_aggregates``. Nothing wrote to them: provider data storage has
not been authorized (see docs/PHASE03_1_MARKET_PRICING.md, provider
authorization), and the service keeps snapshots in process memory only. Those
tables were therefore removed from this migration rather than shipped as dead
schema that implies persistent pricing storage exists.

No monetary columns are involved here; the service stores money as integer
minor units in memory. If persistent snapshots are authorized later, they can
be added with their own migration (``BIGINT`` minor units, never floats).

Downgrade drops exactly the two tables this revision owns.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_provider_limiter",
        sa.Column("provider", sa.String(length=32), primary_key=True),
        sa.Column("window_start", sa.Float(), nullable=False),
        sa.Column("window_used", sa.Integer(), nullable=False),
        sa.Column("cooldown_until", sa.Float(), nullable=False),
        sa.Column("strikes", sa.Integer(), nullable=False),
    )
    op.create_table(
        "market_provider_pacing",
        sa.Column("provider", sa.String(length=32), primary_key=True),
        sa.Column("dataset", sa.String(length=16), primary_key=True),
        sa.Column("next_refresh_at", sa.Float(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("market_provider_pacing")
    op.drop_table("market_provider_limiter")
