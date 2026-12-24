import logging
from datetime import datetime, timezone
from sqlalchemy import (
    create_engine,
    event,
    String,
    Integer,
    Boolean,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    JSON,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from app.core.config import settings


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    steam_id: Mapped[str] = mapped_column(String(17), unique=True)
    # Last valid Steam persona name. Empty until a real profile lookup
    # succeeds; no fabricated placeholder is ever stored or displayed.
    nickname: Mapped[str] = mapped_column(String(255), default="")
    avatar: Mapped[str] = mapped_column(String(500), default="")
    profile_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    faceit_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True
    )
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Session(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    csrf: Mapped[str] = mapped_column(String(100))
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class LoginState(Base):
    __tablename__ = "login_states"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Favorite(Base):
    __tablename__ = "favorites"
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[str] = mapped_column(String(100), primary_key=True)


class Snapshot(Base):
    __tablename__ = "snapshots"
    # dedupe_key (user:faceit:55-minute bucket) is unique when present, which
    # makes concurrent recording collapse to a single row at the database
    # level on both PostgreSQL and SQLite. Legacy rows keep NULL until the
    # 0002 migration backfills them.
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_snapshots_dedupe_key"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # FACEIT account the ELO was observed for. Snapshots are only ever shown
    # for the account currently linked to the user. NULL means the row
    # predates migration 0002 and its owner is unknown: such rows are
    # preserved but never attributed, displayed, or counted in interval
    # checks (see elo.has_recent_snapshot / /v1/snapshots).
    faceit_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True
    )
    dedupe_key: Mapped[str | None] = mapped_column(String(220), nullable=True)
    elo: Mapped[int] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, index=True
    )


class Device(Base):
    """A paired desktop detector. Owner-scoped via user_id.

    Status lifecycle: pending -> active (owner confirmation) -> revoked.
    A pending device holds no credential and cannot authenticate.
    """

    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    platform: Mapped[str] = mapped_column(String(20))
    detector_version: Mapped[str] = mapped_column(String(32))
    capture_backend: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Hashed single-use enrollment token (M1 pairing completion only).
    # Cleared once the initial refresh token has been issued.
    enrollment_token_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    enrollment_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    enrollment_issued_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Family issued by enrollment (recovery revokes only this family).
    enrollment_family_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
    )


class DeviceToken(Base):
    """Hash-only device access/refresh token (mirrors ``sessions``).

    Only SHA-256 hashes are stored; plaintext tokens exist only in the
    single response that issues them. Refresh tokens rotate within a
    ``family_id``; re-presenting a rotated token revokes the whole family.
    """

    __tablename__ = "device_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    device_id: Mapped[str] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(8))  # access | refresh
    family_id: Mapped[str] = mapped_column(String(36), index=True)
    # Absolute family deadline (initial refresh issuance + 90 days).
    absolute_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    replaced_by_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class DevicePairingChallenge(Base):
    """Short-lived, single-use pairing challenge (mirrors ``login_states``).

    Both the QR secret and the typed-code fallback are stored only as
    SHA-256 hashes. Atomic consumption via a conditional UPDATE.
    """

    __tablename__ = "device_pairing_challenges"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    secret_hash: Mapped[str] = mapped_column(String(64), unique=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    device_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    claimed_device_id: Mapped[str | None] = mapped_column(
        ForeignKey("devices.id", ondelete="SET NULL"), nullable=True
    )
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("user_id", "event_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    event_id: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(200))
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# SQLAlchemy's engine/pool loggers emit compiled SQL *with bound parameter
# values* at INFO/DEBUG. Statements in this app bind session/CSRF-adjacent
# values, so keep those loggers at WARNING (all parameter-bearing lines are
# INFO/DEBUG) and pass hide_parameters=True as a second layer in case a
# deployment ever enables echo. Database exception *responses* are likewise
# sanitized by the SQLAlchemyError handler in main.py.
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
logging.getLogger("sqlalchemy.pool").setLevel(logging.WARNING)

_is_sqlite = settings.database_url.startswith("sqlite")
engine = create_engine(
    settings.database_url,
    echo=False,
    hide_parameters=True,
    connect_args=(
        {"check_same_thread": False, "timeout": 30} if _is_sqlite else {}
    ),
)

if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        # Concurrent writers (stats requests + sync worker) must serialize on
        # a busy timeout instead of failing with "database is locked"; WAL
        # additionally lets readers proceed while a write is in flight.
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()
SessionLocal = sessionmaker(bind=engine)


def db_session():
    with SessionLocal() as db:
        yield db
