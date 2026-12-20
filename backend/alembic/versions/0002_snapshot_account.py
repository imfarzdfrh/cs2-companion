"""Attribute snapshots to a FACEIT account and deduplicate recording.

Adds ``snapshots.faceit_id`` and a unique ``dedupe_key``
(user:faceit:55-minute bucket). Legacy rows are backfilled with the account
linked at migration time — rows recorded before an account switch that
already happened cannot be re-attributed reliably, so they follow the
current link (documented limitation; new rows are always attributed at
recording time). If legacy rows collide on the same bucket (possible when
the old check-then-insert raced), later rows get a ``:dup<id>`` suffix so
history is preserved while the unique constraint can be created.
"""

from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "snapshots", sa.Column("faceit_id", sa.String(100), nullable=True)
    )
    op.create_index(
        "ix_snapshots_faceit_id", "snapshots", ["faceit_id"], unique=False
    )
    op.add_column(
        "snapshots", sa.Column("dedupe_key", sa.String(220), nullable=True)
    )
    op.execute(
        "UPDATE snapshots SET faceit_id = "
        "(SELECT faceit_id FROM users WHERE users.id = snapshots.user_id)"
    )
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, user_id, faceit_id, recorded_at FROM snapshots ORDER BY id"
        )
    ).fetchall()
    seen = set()
    for snap_id, user_id, faceit_id, recorded_at in rows:
        if not faceit_id or recorded_at is None:
            continue
        # SQLite may hand back DATETIME values as strings via text queries.
        if isinstance(recorded_at, str):
            recorded_at = datetime.fromisoformat(
                recorded_at.replace("Z", "+00:00")
            )
        moment = (
            recorded_at
            if recorded_at.tzinfo is not None
            else recorded_at.replace(tzinfo=timezone.utc)
        )
        bucket = int(moment.timestamp()) // 3300
        key = f"{user_id}:{faceit_id}:{bucket}"
        if key in seen:
            key = f"{key}:dup{snap_id}"
        seen.add(key)
        bind.execute(
            sa.text("UPDATE snapshots SET dedupe_key = :k WHERE id = :id"),
            {"k": key, "id": snap_id},
        )
    # Batch mode: SQLite cannot ALTER ADD CONSTRAINT; on PostgreSQL batch
    # mode emits a plain ALTER TABLE ... ADD CONSTRAINT.
    with op.batch_alter_table("snapshots") as batch:
        batch.create_unique_constraint(
            "uq_snapshots_dedupe_key", ["dedupe_key"]
        )


def downgrade():
    with op.batch_alter_table("snapshots") as batch:
        batch.drop_constraint("uq_snapshots_dedupe_key", type_="unique")
        batch.drop_index("ix_snapshots_faceit_id")
        batch.drop_column("dedupe_key")
        batch.drop_column("faceit_id")
