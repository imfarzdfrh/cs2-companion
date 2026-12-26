"""Phase 02-B M2: detector event ingestion, idempotency, lifecycle.

Additive only: creates ``detector_sessions``, ``match_events`` and
``dedup_keys``; no existing table is altered. Down_revision is ``0004``
(verified single Alembic head on merged main ``c2dd450`` at
implementation time; PR #18 merged M1, no open PR adds a migration).

Downgrade drops the new tables only and is disposable-databases-only:
production rollback is via ``DETECTOR_INGESTION_ENABLED=false``, not a
downgrade. Partial unique indexes (supported identically by PostgreSQL
and SQLite) guarantee at most one found row and one expired row per
``(device_id, detector_session_id, event_id)``.
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "detector_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "device_id",
            sa.String(36),
            sa.ForeignKey("devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("detector_session_id", sa.String(64), nullable=False),
        sa.Column(
            "last_sequence_number", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("last_monotonic_timestamp", sa.Float()),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("last_active_event_id", sa.String(128)),
        sa.Column("heartbeat_state", sa.String(10)),
        sa.Column("frames_processed_last", sa.Integer()),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "device_id",
            "detector_session_id",
            name="uq_detector_sessions_device_session",
        ),
    )
    op.create_index(
        "ix_detector_sessions_device_id", "detector_sessions", ["device_id"]
    )

    op.create_table(
        "match_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "device_id",
            sa.String(36),
            sa.ForeignKey("devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("event_id", sa.String(128), nullable=False),
        sa.Column("detector_session_id", sa.String(64), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column(
            "occurred_at_utc", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column("monotonic_timestamp", sa.Float(), nullable=False),
        sa.Column("confidence", sa.Float()),
        sa.Column("template_confidence", sa.Float()),
        sa.Column("ocr_confidence", sa.Float()),
        sa.Column("frame_width", sa.Integer()),
        sa.Column("frame_height", sa.Integer()),
        sa.Column(
            "schema_version", sa.Integer(), nullable=False, server_default="1"
        ),
        sa.Column("expiry_reason", sa.String(20)),
        sa.Column("idempotency_key", sa.String(256), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("valid_until", sa.DateTime(timezone=True)),
        sa.Column("expired_at", sa.DateTime(timezone=True)),
        sa.Column(
            "related_event_id",
            sa.String(36),
            sa.ForeignKey("match_events.id", ondelete="SET NULL"),
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('match_found', 'match_expired')",
            name="ck_match_events_kind",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'expired', 'orphan')",
            name="ck_match_events_status",
        ),
        sa.CheckConstraint(
            "expiry_reason IS NULL OR expiry_reason IN "
            "('disappearance', 'age', 'shutdown', 'invalidated', "
            "'heartbeat_absent', 'server_timeout', 'device_revoked', "
            "'heartbeat_stale', 'validity_elapsed')",
            name="ck_match_events_expiry_reason",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_match_events_confidence",
        ),
        sa.CheckConstraint(
            "template_confidence IS NULL OR "
            "(template_confidence >= 0 AND template_confidence <= 1)",
            name="ck_match_events_template_confidence",
        ),
        sa.CheckConstraint(
            "ocr_confidence IS NULL OR (ocr_confidence >= 0 AND ocr_confidence <= 1)",
            name="ck_match_events_ocr_confidence",
        ),
        sa.CheckConstraint(
            "sequence_number >= 1", name="ck_match_events_sequence"
        ),
        sa.CheckConstraint(
            "frame_width IS NULL OR frame_width > 0",
            name="ck_match_events_frame_width",
        ),
        sa.CheckConstraint(
            "frame_height IS NULL OR frame_height > 0",
            name="ck_match_events_frame_height",
        ),
    )
    op.create_index(
        "ix_match_events_user_id", "match_events", ["user_id"]
    )
    op.create_index(
        "ix_match_events_device_id", "match_events", ["device_id"]
    )
    op.create_index(
        "ix_match_events_user_received",
        "match_events",
        ["user_id", "received_at"],
    )
    op.create_index(
        "ix_match_events_device_status", "match_events", ["device_id", "status"]
    )
    op.create_index(
        "ix_match_events_device_event", "match_events", ["device_id", "event_id"]
    )
    op.create_index(
        "uq_match_events_found_event",
        "match_events",
        ["device_id", "detector_session_id", "event_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'match_found'"),
        sqlite_where=sa.text("kind = 'match_found'"),
    )
    op.create_index(
        "uq_match_events_expired_event",
        "match_events",
        ["device_id", "detector_session_id", "event_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'match_expired'"),
        sqlite_where=sa.text("kind = 'match_expired'"),
    )

    op.create_table(
        "dedup_keys",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "device_id",
            sa.String(36),
            sa.ForeignKey("devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key_type", sa.String(16), nullable=False),
        sa.Column("key_value", sa.String(256), nullable=False),
        sa.Column(
            "match_event_id",
            sa.String(36),
            sa.ForeignKey("match_events.id", ondelete="CASCADE"),
        ),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "device_id", "key_type", "key_value", name="uq_dedup_keys_scope"
        ),
    )
    op.create_index("ix_dedup_keys_device_id", "dedup_keys", ["device_id"])
    op.create_index("ix_dedup_keys_expires_at", "dedup_keys", ["expires_at"])


def downgrade():
    op.drop_index("ix_dedup_keys_expires_at", table_name="dedup_keys")
    op.drop_index("ix_dedup_keys_device_id", table_name="dedup_keys")
    op.drop_table("dedup_keys")
    op.drop_index("uq_match_events_expired_event", table_name="match_events")
    op.drop_index("uq_match_events_found_event", table_name="match_events")
    op.drop_index("ix_match_events_device_event", table_name="match_events")
    op.drop_index("ix_match_events_device_status", table_name="match_events")
    op.drop_index("ix_match_events_user_received", table_name="match_events")
    op.drop_index("ix_match_events_device_id", table_name="match_events")
    op.drop_index("ix_match_events_user_id", table_name="match_events")
    op.drop_table("match_events")
    op.drop_index("ix_detector_sessions_device_id", table_name="detector_sessions")
    op.drop_table("detector_sessions")
