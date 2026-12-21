"""Attribute snapshots to a FACEIT account and deduplicate recording.

Adds ``snapshots.faceit_id`` and a unique ``dedupe_key``
(user:<owner>:55-minute bucket).

Attribution policy: snapshots recorded before this migration have no
reliable owner. The account linked at migration time proves nothing about
rows recorded earlier (the user may have switched accounts before the
migration ran), so legacy rows keep ``faceit_id=NULL`` forever unless
reliable evidence attributes them later. They are preserved byte-for-byte
(values and timestamps) but are never shown in an account chart and never
counted by interval checks. Legacy dedupe keys use a ``legacy`` sentinel
owner purely to keep the unique constraint meaningful; no account is
implied.

Downgrade warning: downgrading drops ``faceit_id`` and ``dedupe_key`` —
the attribution metadata. Snapshot rows themselves survive, but which
account each row was observed for becomes unrecoverable, and re-upgrading
cannot restore it. Never downgrade a database containing valuable data
for any reason (including "rebuild" advice): run downgrades only on
disposable test databases, or on a restored backup you can afford to lose
attribution on.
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
    # Legacy rows stay unattributed (faceit_id=NULL). Their dedupe keys use
    # a "legacy" sentinel owner so the unique constraint holds without
    # implying any account ever owned them.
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
    # Drops attribution metadata only; snapshot rows/values/timestamps are
    # preserved. See the module docstring: never downgrade a database
    # whose attribution you still need.
    with op.batch_alter_table("snapshots") as batch:
        batch.drop_constraint("uq_snapshots_dedupe_key", type_="unique")
        batch.drop_index("ix_snapshots_faceit_id")
        batch.drop_column("dedupe_key")
        batch.drop_column("faceit_id")
