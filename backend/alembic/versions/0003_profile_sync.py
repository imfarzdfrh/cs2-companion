"""Track Steam profile sync and retire fabricated placeholder names.

The pre-0003 backend stored a fabricated fallback (``Player``) when Steam
profile data was unavailable, and the Steam adapter returned ``Steam player``
/ ``Private player`` sentinels. Those are not real persona names: this
migration clears them so the stored name is either a real Steam ``personaname``
or empty. An empty name is rendered by the app as a loading or explicit
error/retry state, never as an invented identity.

``profile_synced_at`` records when the last successful Steam profile sync
happened for the account. ``nickname`` is widened to 255 characters so long
persona names are stored without truncation inside the documented bound.

Downgrade restores the old schema (dropping sync metadata and truncating any
name longer than 120 characters), matching the 0001 column definition.
"""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Exact strings old code paths could invent when Steam profile data was
# missing. A real Steam account named exactly one of these re-acquires its
# real name on the next profile sync.
LEGACY_PLACEHOLDERS = ("Player", "Steam player", "Private player")


def upgrade():
    bind = op.get_bind()
    with op.batch_alter_table("users") as batch:
        batch.alter_column(
            "nickname",
            existing_type=sa.String(120),
            type_=sa.String(255),
            existing_nullable=False,
        )
        batch.add_column(
            sa.Column("profile_synced_at", sa.DateTime(timezone=True), nullable=True)
        )
    for placeholder in LEGACY_PLACEHOLDERS:
        bind.execute(
            sa.text("UPDATE users SET nickname = '' WHERE nickname = :value"),
            {"value": placeholder},
        )


def downgrade():
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE users SET nickname = substr(nickname, 1, 120)"
            " WHERE length(nickname) > 120"
        )
    )
    with op.batch_alter_table("users") as batch:
        batch.alter_column(
            "nickname",
            existing_type=sa.String(255),
            type_=sa.String(120),
            existing_nullable=False,
        )
        batch.drop_column("profile_synced_at")
