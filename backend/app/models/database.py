import logging
from datetime import datetime, timezone
from sqlalchemy import (
    CheckConstraint,
    Float,
    Index,
    create_engine,
    event,
    String,
    Integer,
    Boolean,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    JSON,
    text,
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
    steam_accounts: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    csrf: Mapped[str] = mapped_column(String(100))
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class LoginState(Base):
    add_to_session: Mapped[str | None] = mapped_column(String(64), nullable=True)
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


class DetectorSession(Base):
    """Per-(device, detector session) ordering and heartbeat state (M2).

    ``last_sequence_number`` / ``last_monotonic_timestamp`` advance only
    inside the ingestion transaction that accepts an event. Heartbeat
    fields are server-receipt facts (``last_heartbeat_at`` is when the
    server received the beat, never a client clock).
    """

    __tablename__ = "detector_sessions"
    __table_args__ = (
        UniqueConstraint(
            "device_id", "detector_session_id", name="uq_detector_sessions_device_session"
        ),
        Index(
            "uq_detector_sessions_device_generation",
            "device_id",
            "session_generation",
            unique=True,
            sqlite_where=text("session_generation IS NOT NULL"),
            postgresql_where=text("session_generation IS NOT NULL"),
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    detector_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    last_sequence_number: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    last_monotonic_timestamp: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_active_event_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    heartbeat_state: Mapped[str | None] = mapped_column(String(10), nullable=True)
    frames_processed_last: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Server-issued generation (session registration, migration 0006):
    # unique per device among non-NULL values; NULL until registered.
    session_generation: Mapped[int | None] = mapped_column(Integer, nullable=True)
    heartbeat_sequence_last: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MatchEvent(Base):
    """One accepted detector event (M2). ``match_found`` rows are the
    durable alert/match record; ``match_expired`` rows close a found row
    (or are stored ``orphan`` when no found exists yet).

    Session ordering and the partial unique indexes below are the
    database-level backstops for the ingestion transaction: at most one
    found row (and at most one expired row) per
    ``(device_id, detector_session_id, event_id)``.
    """

    __tablename__ = "match_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('match_found', 'match_expired')", name="ck_match_events_kind"
        ),
        CheckConstraint(
            "status IN ('active', 'expired', 'orphan')",
            name="ck_match_events_status",
        ),
        CheckConstraint(
            "expiry_reason IS NULL OR expiry_reason IN "
            "('disappearance', 'age', 'shutdown', 'invalidated', "
            "'heartbeat_absent', 'server_timeout', 'device_revoked', "
            "'heartbeat_stale', 'validity_elapsed')",
            name="ck_match_events_expiry_reason",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_match_events_confidence",
        ),
        CheckConstraint(
            "template_confidence IS NULL OR "
            "(template_confidence >= 0 AND template_confidence <= 1)",
            name="ck_match_events_template_confidence",
        ),
        CheckConstraint(
            "ocr_confidence IS NULL OR (ocr_confidence >= 0 AND ocr_confidence <= 1)",
            name="ck_match_events_ocr_confidence",
        ),
        CheckConstraint(
            "sequence_number >= 1", name="ck_match_events_sequence"
        ),
        CheckConstraint(
            "frame_width IS NULL OR frame_width > 0",
            name="ck_match_events_frame_width",
        ),
        CheckConstraint(
            "frame_height IS NULL OR frame_height > 0",
            name="ck_match_events_frame_height",
        ),
        Index(
            "uq_match_events_found_event",
            "device_id",
            "detector_session_id",
            "event_id",
            unique=True,
            sqlite_where=text("kind = 'match_found'"),
            postgresql_where=text("kind = 'match_found'"),
        ),
        Index(
            "uq_match_events_expired_event",
            "device_id",
            "detector_session_id",
            "event_id",
            unique=True,
            sqlite_where=text("kind = 'match_expired'"),
            postgresql_where=text("kind = 'match_expired'"),
        ),
        Index(
            "ix_match_events_user_received", "user_id", "received_at"
        ),
        Index(
            "ix_match_events_device_status", "device_id", "status"
        ),
        Index("ix_match_events_device_event", "device_id", "event_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    device_id: Mapped[str] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    detector_session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    occurred_at_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    monotonic_timestamp: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    template_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    frame_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    frame_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    schema_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    expiry_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(256), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, nullable=False
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    related_event_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("match_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, nullable=False
    )


class DedupKey(Base):
    """Durable idempotency record (30-day TTL, independent of the
    90-day ``match_events`` retention). ``payload_hash`` distinguishes an
    exact replay from conflicting reuse of the same key."""

    __tablename__ = "dedup_keys"
    __table_args__ = (
        UniqueConstraint(
            "device_id", "key_type", "key_value", name="uq_dedup_keys_scope"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    key_type: Mapped[str] = mapped_column(String(16), nullable=False)
    key_value: Mapped[str] = mapped_column(String(256), nullable=False)
    match_event_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("match_events.id", ondelete="CASCADE"),
        nullable=True,
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )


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
