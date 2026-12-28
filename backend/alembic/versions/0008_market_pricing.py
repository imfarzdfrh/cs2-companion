"""Phase 03.1: market pricing normalized tables and persistent limiter state.

Adds:
- ``market_items``: canonical composite skin identity (``skin_key``)
- ``market_price_snapshots``: provider/currency price points in integer minor units
- ``market_sales_aggregates``: rolling aggregated sales stats (NOT a time-series)
- ``market_provider_limiter``: shared persistent quota/cooldown/pacing state

All monetary columns use ``BigInteger`` minor units (never floating-point).
Downgrade drops only these four tables.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "market_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("skin_key", sa.String(length=255), nullable=False),
        sa.Column("market_hash_name", sa.String(length=255), nullable=False),
        sa.Column("variant", sa.String(length=80), nullable=True),
        sa.Column("weapon", sa.String(length=80), nullable=True),
        sa.Column("exterior", sa.String(length=32), nullable=True),
        sa.Column("is_stattrak", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_souvenir", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.UniqueConstraint("skin_key", name="uq_market_items_skin_key"),
    )
    op.create_index("ix_market_items_market_hash_name", "market_items", ["market_hash_name"])

    op.create_table(
        "market_price_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "market_item_id",
            sa.Integer(),
            sa.ForeignKey("market_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("listing_min_minor", sa.BigInteger(), nullable=True),
        sa.Column("listing_max_minor", sa.BigInteger(), nullable=True),
        sa.Column("listing_mean_minor", sa.BigInteger(), nullable=True),
        sa.Column("listing_median_minor", sa.BigInteger(), nullable=True),
        sa.Column("suggested_price_minor", sa.BigInteger(), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("source_updated_at", sa.String(length=40), nullable=True),
        sa.Column("fetched_at", sa.String(length=40), nullable=False),
        sa.UniqueConstraint(
            "market_item_id",
            "provider",
            "currency",
            name="uq_market_price_snapshots_item_provider_ccy",
        ),
    )

    op.create_table(
        "market_sales_aggregates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "market_item_id",
            sa.Integer(),
            sa.ForeignKey("market_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("period", sa.String(length=16), nullable=False),
        sa.Column("min_minor", sa.BigInteger(), nullable=True),
        sa.Column("max_minor", sa.BigInteger(), nullable=True),
        sa.Column("avg_minor", sa.BigInteger(), nullable=True),
        sa.Column("median_minor", sa.BigInteger(), nullable=True),
        sa.Column("volume", sa.Integer(), nullable=True),
        sa.Column("fetched_at", sa.String(length=40), nullable=False),
        sa.UniqueConstraint(
            "market_item_id",
            "provider",
            "currency",
            "period",
            name="uq_market_sales_agg_item_provider_ccy_period",
        ),
    )

    op.create_table(
        "market_provider_limiter",
        sa.Column("provider", sa.String(length=32), primary_key=True),
        sa.Column("window_start", sa.Float(), nullable=False),
        sa.Column("window_used", sa.Integer(), nullable=False),
        sa.Column("cooldown_until", sa.Float(), nullable=False),
        sa.Column("next_refresh_at", sa.Float(), nullable=False),
    )


def downgrade():
    op.drop_table("market_provider_limiter")
    op.drop_table("market_sales_aggregates")
    op.drop_table("market_price_snapshots")
    op.drop_index("ix_market_items_market_hash_name", table_name="market_items")
    op.drop_table("market_items")
