"""Phase 02-B M2 targeted completion: session generation + heartbeat sequence.

Additive only: adds nullable ``session_generation`` (server-issued at
session registration, unique per device among registered sessions) and
``heartbeat_sequence_last`` to ``detector_sessions``. Existing rows keep
NULL generation until their session registers; heartbeats before
registration are rejected, so no historical beat can establish a session
retroactively. Downgrade drops only the new columns/index and is
disposable-databases-only (production rollback is
``DETECTOR_INGESTION_ENABLED=false``).
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "detector_sessions",
        sa.Column("session_generation", sa.Integer(), nullable=True),
    )
    op.add_column(
        "detector_sessions",
        sa.Column("heartbeat_sequence_last", sa.Integer(), nullable=True),
    )
    op.create_index(
        "uq_detector_sessions_device_generation",
        "detector_sessions",
        ["device_id", "session_generation"],
        unique=True,
        postgresql_where=sa.text("session_generation IS NOT NULL"),
        sqlite_where=sa.text("session_generation IS NOT NULL"),
    )


def downgrade():
    op.drop_index(
        "uq_detector_sessions_device_generation",
        table_name="detector_sessions",
    )
    op.drop_column("detector_sessions", "heartbeat_sequence_last")
    op.drop_column("detector_sessions", "session_generation")
