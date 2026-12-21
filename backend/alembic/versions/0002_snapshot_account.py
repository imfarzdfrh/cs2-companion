"""Attribute snapshots to a FACEIT account and deduplicate recording.

Adds ``snapshots.faceit_id``, a unique ``dedupe_key``
(user:<owner>:55-minute bucket), and ``users.legacy_faceit_id``.

Backfill policy (revised during PR review, before first merge): legacy
snapshots are NOT retro-attributed to whatever account happens to be
linked now — a user who switched accounts before this migration would
show the previous account's ELO under the new one. Instead legacy rows
keep ``faceit_id=NULL`` (owner unknown) and the account linked at
migration time is recorded once on the user (``legacy_faceit_id``).
Legacy rows are only ever displayed/counted while that account is still
the linked one. Legacy dedupe keys use a ``legacy`` sentinel owner.

Note: this revision was amended before the PR merged. A local database
that already applied an earlier draft of 0002 must be rebuilt
(downgrade base, upgrade head) — acceptable pre-merge; production applies
this migration exactly once, as written here.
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
    op.add_column(
        "users", sa.Column("legacy_faceit_id", sa.String(100), nullable=True)
    )
    # Whoever is linked at migration time owns the pre-migration history.
    op.execute("UPDATE users SET legacy_faceit_id = faceit_id")
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, user_id, recorded_at FROM snapshots ORDER BY id"
        )
    ).fetchall()
    seen = set()
    for snap_id, user_id, recorded_at in rows:
        if recorded_at is None:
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
        key = f"{user_id}:legacy:{bucket}"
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
    with op.batch_alter_table("users") as batch:
        batch.drop_column("legacy_faceit_id")
