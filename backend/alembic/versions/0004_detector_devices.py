"""Phase 02-B M1: device pairing challenges, devices, device tokens.

Additive only: creates three new tables and does not alter any existing
table. Down_revision is 0003 (verified head on main 08256a3 at
implementation time; re-verify `alembic heads` before merging).

Downgrade drops the new tables only and is disposable-databases-only,
matching the 0002 rule: production rollback is via the
DETECTOR_DEVICES_ENABLED feature flag, not a downgrade.
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "devices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("detector_version", sa.String(32), nullable=False),
        sa.Column("capture_backend", sa.String(20)),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("enrollment_token_hash", sa.String(64)),
        sa.Column("enrollment_expires_at", sa.DateTime(timezone=True)),
        sa.Column("enrollment_issued_at", sa.DateTime(timezone=True)),
        sa.Column("enrollment_family_id", sa.String(36)),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"])
    op.create_index(
        "ix_devices_enrollment_token_hash", "devices", ["enrollment_token_hash"]
    )
    op.create_index(
        "ix_devices_enrollment_family_id", "devices", ["enrollment_family_id"]
    )

    op.create_table(
        "device_tokens",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column(
            "device_id",
            sa.String(36),
            sa.ForeignKey("devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("family_id", sa.String(36), nullable=False),
        sa.Column("absolute_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("replaced_by_hash", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_device_tokens_device_id", "device_tokens", ["device_id"])
    op.create_index("ix_device_tokens_family_id", "device_tokens", ["family_id"])
    op.create_index("ix_device_tokens_expires_at", "device_tokens", ["expires_at"])

    op.create_table(
        "device_pairing_challenges",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("secret_hash", sa.String(64), unique=True, nullable=False),
        sa.Column("code_hash", sa.String(64), unique=True, nullable=False),
        sa.Column("device_name", sa.String(100)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "claimed_device_id",
            sa.String(36),
            sa.ForeignKey("devices.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "failed_attempts", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.create_index(
        "ix_device_pairing_challenges_user_id",
        "device_pairing_challenges",
        ["user_id"],
    )
    op.create_index(
        "ix_device_pairing_challenges_expires_at",
        "device_pairing_challenges",
        ["expires_at"],
    )


def downgrade():
    op.drop_index(
        "ix_device_pairing_challenges_expires_at",
        table_name="device_pairing_challenges",
    )
    op.drop_index(
        "ix_device_pairing_challenges_user_id", table_name="device_pairing_challenges"
    )
    op.drop_table("device_pairing_challenges")
    op.drop_index("ix_device_tokens_expires_at", table_name="device_tokens")
    op.drop_index("ix_device_tokens_family_id", table_name="device_tokens")
    op.drop_index("ix_device_tokens_device_id", table_name="device_tokens")
    op.drop_table("device_tokens")
    op.drop_index("ix_devices_enrollment_token_hash", table_name="devices")
    op.drop_index("ix_devices_enrollment_family_id", table_name="devices")
    op.drop_index("ix_devices_user_id", table_name="devices")
    op.drop_table("devices")
