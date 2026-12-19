"""
SQLite persistence layer for classified emails.

All reads return pandas DataFrames.
All writes accept dicts or lists of dicts.

Performance features:
  - WAL journal mode for concurrent read/write support
  - In-memory TTL cache for stats queries (30-second TTL)
  - Pagination support via limit/offset parameters
"""

import sqlite3
import time
import pandas as pd
from datetime import datetime, timezone, timedelta
from pathlib import Path
from loguru import logger

from config.settings import DB_PATH

SCHEMA_PATH = Path(__file__).parent / "schema.sql"

# ── Stats cache ──────────────────────────────────────────────────────────────
_stats_cache: dict[str, dict] = {}
_STATS_TTL = 30  # seconds


def _invalidate_cache():
    """Clear the stats cache (called on writes)."""
    _stats_cache.clear()


def _conn() -> sqlite3.Connection:
    """Create a database connection with WAL mode for concurrent access."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH))
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_db() -> None:
    """Create tables if they do not exist. Safe to call multiple times."""
    schema = SCHEMA_PATH.read_text()
    with _conn() as con:
        con.execute("BEGIN IMMEDIATE")
        cols = list(con.execute("PRAGMA table_info(emails)"))
        if cols and [c[1] for c in cols if c[5]] == ["id"]:
            # Preserve all old rows and indexes, including pre-HR databases.
            con.execute("ALTER TABLE emails RENAME TO legacy_inbox_emails")
            con.execute(schema.split(";")[0])
            names = [c[1] for c in cols]
            for name, kind in ((c[1], c[2]) for c in cols):
                if name not in {c[1] for c in con.execute("PRAGMA table_info(emails)")}:
                    con.execute(f'ALTER TABLE emails ADD COLUMN "{name}" {kind}')
            fields = ", ".join(f'"{n}"' for n in names)
            values = fields.replace('"owner_email"', "COALESCE(owner_email, '')")
            con.execute(f"INSERT INTO emails ({fields}) SELECT {values} FROM legacy_inbox_emails")
            con.execute("DROP TABLE legacy_inbox_emails")
        con.executescript(schema)
    _invalidate_cache()
    logger.info("Database initialised at {}", DB_PATH)


def migrate_hr_columns() -> None:
    """
    Safely add HR classification columns to existing databases.
    Idempotent — silently ignores if columns already exist.
    """
    new_columns = [
        ("body_preview",        "TEXT"),
        ("hr_category",         "TEXT"),
        ("hr_confidence",       "REAL DEFAULT 0.0"),
        ("hr_matched_keywords", "TEXT"),
        ("classification_mode", "TEXT DEFAULT 'standard'"),
        ("hr_reasoning",        "TEXT"),
        ("is_read",             "INTEGER DEFAULT 0"),
        ("owner_email",         "TEXT"),
    ]

    with _conn() as con:
        for col_name, col_type in new_columns:
            try:
                con.execute(f"ALTER TABLE emails ADD COLUMN {col_name} {col_type}")
                logger.debug("Added column '{}' to emails table.", col_name)
            except sqlite3.OperationalError:
                pass  # Column already exists

        # Add indexes (idempotent via IF NOT EXISTS)
        con.execute("CREATE INDEX IF NOT EXISTS idx_hr_category ON emails(hr_category)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_classification_mode ON emails(classification_mode)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_is_read ON emails(is_read)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_owner_email ON emails(owner_email)")


def upsert_email(record: dict) -> None:
    """
    Insert or replace a classified email record.
    record must contain all columns from schema.sql.
    """
    record = dict(record, owner_email=record.get("owner_email") or "")
    record.setdefault("classified_at", datetime.now(timezone.utc).isoformat())
    cols = ", ".join(record.keys())
    placeholders = ", ".join(["?"] * len(record))
    changes = ", ".join(f"{k}=excluded.{k}" for k in record if k not in {"owner_email","id"})
    sql = (f"INSERT INTO emails ({cols}) VALUES ({placeholders}) "
           f"ON CONFLICT(owner_email,id) DO UPDATE SET {changes}")
    with _conn() as con:
        con.execute(sql, list(record.values()))
    _invalidate_cache()


def load_email_record(email_id: str, owner_email: str | None = None) -> dict | None:
    """Return one email row as a dict, or None when it does not exist."""
    with _conn() as con:
        con.row_factory = sqlite3.Row
        sql = "SELECT * FROM emails WHERE id = ?"
        params = [email_id]
        if owner_email:
            sql += " AND owner_email = ?"
            params.append(owner_email)
        row = con.execute(sql, params).fetchone()
        return dict(row) if row else None


def bulk_upsert(records: list[dict]) -> None:
    """Batch upsert a list of email records."""
    for r in records:
        upsert_email(r)
    logger.info("Upserted {} email records.", len(records))


def mark_as_read(email_id: str, owner_email: str | None = None) -> bool:
    """Mark a single email as read. Returns True if a row was updated."""
    with _conn() as con:
        if owner_email is None:  # Compatibility for the single-account CLI.
            owners = con.execute("SELECT owner_email FROM emails WHERE id=?", (email_id,)).fetchall()
            if len(owners) != 1:
                return False
            owner_email = owners[0][0]
        cur = con.execute("UPDATE emails SET is_read = 1 WHERE id = ? AND owner_email = ?", (email_id, owner_email))
        updated = cur.rowcount > 0
    if updated:
        logger.debug("Marked email {} as read.", email_id)
    return updated


def get_unread_count(mode: str | None = None, owner_email: str | None = None) -> int:
    """Return count of unread emails, optionally filtered by classification mode and owner."""
    with _conn() as con:
        if mode == "hr":
            sql = (
                "SELECT COUNT(*) FROM emails WHERE is_read = 0 "
                "AND classification_mode = 'hr' AND hr_category IS NOT NULL AND hr_category != 'NON_HR'"
            )
            params = []
        elif mode == "standard":
            sql = "SELECT COUNT(*) FROM emails WHERE is_read = 0 AND (classification_mode = 'standard' OR classification_mode IS NULL)"
            params = []
        else:
            sql = "SELECT COUNT(*) FROM emails WHERE is_read = 0"
            params = []

        if owner_email:
            sql += " AND owner_email = ?"
            params.append(owner_email)

        cur = con.execute(sql, params)
        return cur.fetchone()[0]


# ── Pagination helpers ───────────────────────────────────────────────────────

def count_all(owner_email: str | None = None, mode: str | None = None) -> int:
    """Return total count of emails, optionally filtered by owner and mode."""
    with _conn() as con:
        if mode == "hr":
            sql = (
                "SELECT COUNT(*) FROM emails WHERE classification_mode = 'hr' "
                "AND (hr_category IS NOT NULL AND hr_category != 'NON_HR')"
            )
        else:
            sql = "SELECT COUNT(*) FROM emails"
        params = []
        if owner_email:
            if "WHERE" in sql:
                sql += " AND owner_email = ?"
            else:
                sql += " WHERE owner_email = ?"
            params.append(owner_email)
        cur = con.execute(sql, params)
        return cur.fetchone()[0]


def load_all(owner_email: str | None = None, limit: int | None = None, offset: int = 0) -> pd.DataFrame:
    """Return all classified emails as a DataFrame, optionally filtered by owner with pagination."""
    with _conn() as con:
        sql = "SELECT * FROM emails"
        params = []
        if owner_email:
            sql += " WHERE owner_email = ?"
            params.append(owner_email)
        sql += " ORDER BY received_at DESC"
        if limit is not None:
            sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
        return pd.read_sql_query(sql, con, params=params)


def load_unread_ids(owner_email: str | None = None) -> set[str]:
    """Return the set of email IDs already in the database."""
    with _conn() as con:
        if owner_email:
            cur = con.execute("SELECT id FROM emails WHERE owner_email = ?", (owner_email,))
        else:
            cur = con.execute("SELECT id FROM emails")
        return {row[0] for row in cur.fetchall()}


def load_standard_classified_ids(owner_email: str | None = None) -> set[str]:
    """Return the set of email IDs already classified in standard mode."""
    with _conn() as con:
        sql = (
            "SELECT id FROM emails WHERE classification_mode = 'standard' "
            "AND status IN ('classified', 'failed')"
        )
        params = []
        if owner_email:
            sql += " AND owner_email = ?"
            params.append(owner_email)
        cur = con.execute(sql, params)
        return {row[0] for row in cur.fetchall()}


def get_stats(owner_email: str | None = None) -> dict:
    """Return aggregated counts per label group. Results are cached for 30 seconds."""
    cache_key = f"stats:{owner_email}"
    if cache_key in _stats_cache and time.time() - _stats_cache[cache_key]["ts"] < _STATS_TTL:
        return _stats_cache[cache_key]["data"]

    df = load_all(owner_email=owner_email)
    if df.empty:
        result = {"email_type": {}, "action": {}, "dept": {}, "priority": {}}
    else:
        result = {
            "email_type": df["email_type_label"].value_counts().to_dict(),
            "action":     df["action_label"].value_counts().to_dict(),
            "dept":       df["dept_label"].value_counts().to_dict(),
            "priority":   df["priority_label"].value_counts().to_dict(),
            "total":      len(df),
        }

    _stats_cache[cache_key] = {"data": result, "ts": time.time()}
    return result


# ── HR-specific query functions ──────────────────────────────────────────────

def load_hr_emails(owner_email: str | None = None, limit: int | None = None, offset: int = 0) -> pd.DataFrame:
    """Return emails classified in HR mode, excluding NON_HR."""
    with _conn() as con:
        sql = (
            "SELECT * FROM emails WHERE classification_mode = 'hr' "
            "AND (hr_category IS NOT NULL AND hr_category != 'NON_HR') "
        )
        params = []
        if owner_email:
            sql += "AND owner_email = ? "
            params.append(owner_email)
        sql += "ORDER BY received_at DESC"
        if limit is not None:
            sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
        return pd.read_sql_query(sql, con, params=params)


def get_hr_stats(owner_email: str | None = None) -> dict:
    """Return aggregated counts for HR categories. Results are cached for 30 seconds."""
    cache_key = f"hr_stats:{owner_email}"
    if cache_key in _stats_cache and time.time() - _stats_cache[cache_key]["ts"] < _STATS_TTL:
        return _stats_cache[cache_key]["data"]

    df = load_hr_emails(owner_email=owner_email)
    if df.empty:
        result = {
            "total_hr": 0,
            "LEAVE_OD": 0, "PAYROLL_COMP": 0, "RECRUITMENT": 0,
            "OFFBOARDING": 0, "HR_ADMIN": 0,
        }
    else:
        counts = df["hr_category"].value_counts().to_dict()
        result = {
            "total_hr":     len(df),
            "LEAVE_OD":     counts.get("LEAVE_OD", 0),
            "PAYROLL_COMP": counts.get("PAYROLL_COMP", 0),
            "RECRUITMENT":  counts.get("RECRUITMENT", 0),
            "OFFBOARDING":  counts.get("OFFBOARDING", 0),
            "HR_ADMIN":     counts.get("HR_ADMIN", 0),
        }

    _stats_cache[cache_key] = {"data": result, "ts": time.time()}
    return result


def load_hr_unclassified_ids(owner_email: str | None = None) -> set[str]:
    """Return IDs of emails not yet HR-classified."""
    with _conn() as con:
        sql = "SELECT id FROM emails WHERE (classification_mode != 'hr' OR classification_mode IS NULL)"
        params = []
        if owner_email:
            sql += " AND owner_email = ?"
            params.append(owner_email)
        cur = con.execute(sql, params)
        return {row[0] for row in cur.fetchall()}


def list_authenticated_accounts() -> list[str]:
    """Return a list of unique owner_email values that have emails in the database."""
    with _conn() as con:
        cur = con.execute(
            "SELECT DISTINCT owner_email FROM emails WHERE owner_email IS NOT NULL ORDER BY owner_email"
        )
        return [row[0] for row in cur.fetchall()]


# ── Pending send queue (reply v2) ────────────────────────────────────────────

def enqueue_pending_send(
    email_id: str,
    gmail_draft_id: str,
    draft_text: str,
    final_text: str,
    delay_seconds: int = 8,
    owner_email: str | None = None,
) -> int:
    """
    Queue a draft for delayed sending.
    Returns the queue_id (row ID) used to cancel later.
    """
    send_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
    with _conn() as con:
        cur = con.execute(
            """INSERT INTO pending_sends
               (email_id, gmail_draft_id, draft_text, final_text,
                status, scheduled_send_at, owner_email)
               VALUES (?, ?, ?, ?, 'scheduled', ?, ?)""",
            (email_id, gmail_draft_id, draft_text, final_text,
             send_at.isoformat(), owner_email),
        )
        queue_id = cur.lastrowid
    logger.info(
        "Enqueued pending send {} for email {} (delay={}s)",
        queue_id, email_id, delay_seconds,
    )
    return queue_id


def cancel_pending_send(queue_id: int, owner_email: str | None = None) -> bool:
    """
    Cancel a queued send if it hasn't fired yet.
    Returns True if cancelled, False if already sent/cancelled.
    """
    with _conn() as con:
        sql = "UPDATE pending_sends SET status = 'cancelled' WHERE id = ? AND status = 'scheduled'"
        params = [queue_id]
        if owner_email:
            sql += " AND owner_email = ?"
            params.append(owner_email)
        cur = con.execute(
            sql,
            params,
        )
        cancelled = cur.rowcount > 0
    if cancelled:
        logger.info("Cancelled pending send {}", queue_id)
    else:
        logger.warning("Cannot cancel pending send {} — not in 'scheduled' state", queue_id)
    return cancelled


def load_pending_send(queue_id: int, owner_email: str | None = None) -> dict | None:
    """Return one pending send row as a dict, optionally scoped by owner."""
    with _conn() as con:
        con.row_factory = sqlite3.Row
        sql = "SELECT * FROM pending_sends WHERE id = ?"
        params = [queue_id]
        if owner_email:
            sql += " AND owner_email = ?"
            params.append(owner_email)
        row = con.execute(sql, params).fetchone()
        return dict(row) if row else None


def get_due_pending_sends() -> list[dict]:
    """Return all pending sends that are due (scheduled + send_at <= now)."""
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as con:
        con.row_factory = sqlite3.Row
        cur = con.execute(
            "SELECT * FROM pending_sends WHERE status = 'scheduled' AND scheduled_send_at <= ?",
            (now,),
        )
        return [dict(row) for row in cur.fetchall()]


def claim_pending_send(queue_id: int) -> bool:
    """Atomically exclude cancelled or already claimed drafts, even across processes."""
    with _conn() as con:
        return con.execute(
            "UPDATE pending_sends SET status='sending' WHERE id=? AND status='scheduled' AND scheduled_send_at<=?",
            (queue_id, datetime.now(timezone.utc).isoformat()),
        ).rowcount == 1


def mark_pending_send(queue_id: int, status: str) -> None:
    """Update the status of a pending send row."""
    with _conn() as con:
        con.execute(
            "UPDATE pending_sends SET status = ? WHERE id = ?",
            (status, queue_id),
        )
    logger.debug("Marked pending send {} as '{}'", queue_id, status)


def log_sent_reply(
    email_id: str,
    draft_text: str,
    final_text: str,
    message_id: str,
    owner_email: str | None = None,
) -> None:
    """Record a successfully sent reply in the audit table."""
    with _conn() as con:
        con.execute(
            """INSERT INTO sent_replies
               (email_id, draft_text, final_text, message_id, owner_email)
               VALUES (?, ?, ?, ?, ?)""",
            (email_id, draft_text, final_text, message_id, owner_email),
        )
    logger.info("Logged sent reply for email {} (message_id={})", email_id, message_id)
