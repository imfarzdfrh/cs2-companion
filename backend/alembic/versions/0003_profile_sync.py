"""Track Steam profile sync and retire fabricated placeholder names.

The pre-0003 backend could store a fabricated fallback (``Player`` when no
Steam profile had ever been fetched, ``Steam player`` when the Steam Web API
key was missing, ``Private player`` when Steam returned no player summary).
Those strings are indistinguishable by value alone from a REAL Steam
``personaname`` that happens to be exactly the same text, so a placeholder is
cleared only when there is no evidence that a real Steam profile was ever
fetched for the row: when ``avatar`` is empty as well. A successful Steam
lookup always stored ``avatarfull`` together with ``personaname``, so a user
whose real persona name is ``Player``, ``Steam player`` or ``Private player``
keeps the name and avatar verified from Steam.

Cleared rows become empty so the app renders a loading or explicit
error/retry state (never an invented identity) until the next profile sync
stores the real Steam name.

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
# missing. Only rows whose avatar is also empty are treated as fabricated:
# a real Steam user named exactly one of these strings still has the avatar
# that the successful Steam lookup stored alongside the name.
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
        # Never clear a name that could be a real Steam persona name: a
        # fabricated value was always stored with an empty avatar, while a
        # real lookup stored avatarfull (a non-empty URL) together with the
        # name. Rows whose real persona name equals a placeholder keep it.
        bind.execute(
            sa.text(
                "UPDATE users SET nickname = ''"
                " WHERE nickname = :value"
                " AND (avatar IS NULL OR avatar = '')"
            ),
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
