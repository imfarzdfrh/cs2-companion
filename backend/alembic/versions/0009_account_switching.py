"""Remember verified Steam accounts for the lifetime of a browser session."""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    op.add_column("sessions", sa.Column("steam_accounts", sa.JSON()))
    op.add_column("login_states", sa.Column("add_to_session", sa.String(64)))


def downgrade():
    op.drop_column("login_states", "add_to_session")
    op.drop_column("sessions", "steam_accounts")
