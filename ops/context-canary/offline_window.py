"""Candidate offline PostgreSQL exclusion primitive, deliberately CI-only.

This is not a production authorization, custody proof, backup executor or
replacement for the current release guards. No CLI. Never reopen on error.
The caller must keep the control and target connections physically pinned.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import socket

from psycopg import sql
from sqlalchemy import text


class OfflineRefused(RuntimeError):
    pass


def require(ok, code):
    if not ok:
        raise OfflineRefused(code)


@dataclass(frozen=True)
class Identity:
    system_id: str
    database_oid: int
    pid: int
    backend_start: object


def identity(connection):
    row = connection.execute(text("""
        SELECT (pg_control_system()).system_identifier::text,
               datid::bigint, pid, backend_start
        FROM pg_stat_activity WHERE pid=pg_backend_pid()
    """)).one()
    return Identity(*row)


class OfflineWindow:
    """Two pinned connections: control database and target maintenance backend."""

    def __init__(self, control, target, *, fixture_only):
        # Candidate cannot operate on the real database, even if accidentally
        # imported on the control plane. Production admission needs review.
        require(fixture_only is True and socket.gethostname().split(".")[0] == "ci03",
                "OFFLINE_CI_ONLY")
        self.control = control
        self.target = target
        a, b = control.engine.url, target.engine.url
        require(a.host == b.host == "127.0.0.1" and a.port == b.port
                and a.database == "postgres" and b.database == "attention_router_test"
                and a.username == b.username == "ar_test", "OFFLINE_FIXTURE_REQUIRED")
        require(not target.in_transaction(), "OFFLINE_TARGET_TRANSACTION_OPEN")
        require(control.connection.driver_connection.autocommit
                and not target.connection.driver_connection.autocommit,
                "OFFLINE_CONNECTION_MODE_INVALID")
        self.name = b.database
        self.control_id = identity(control)
        with target.begin():
            self.target_id = identity(target)
        require(self.control_id.system_id == self.target_id.system_id
                and self.control_id.database_oid != self.target_id.database_oid,
                "OFFLINE_CLUSTER_MISMATCH")
        self.state = "PREPARED"
        self.observations = []
        # Dedicated session lock for offline operators, not a substitute for
        # database admission or the existing authorization contract.
        oid = self.target_id.database_oid
        self.lock_key = 0x414E440000000000 | oid
        require(control.scalar(text("SELECT pg_try_advisory_lock(:key)"),
                               {"key": self.lock_key}), "OFFLINE_OPERATOR_BUSY")
        self._observe(expected_open=True)

    def _observe(self, *, expected_open):
        require(not self.control.closed and not self.control.invalidated
                and not self.target.closed and not self.target.invalidated,
                "OFFLINE_PINNED_CONNECTION_LOST")
        require(identity(self.control) == self.control_id, "OFFLINE_CONTROL_CHANGED")
        c = self.control
        c.execute(text("SELECT pg_stat_clear_snapshot()"))
        lock = c.scalar(text("""
            SELECT EXISTS(SELECT 1 FROM pg_locks
            WHERE locktype='advisory' AND pid=pg_backend_pid() AND granted
            AND objsubid=1 AND classid::bigint=:hi AND objid::bigint=:lo)
        """), {"hi": self.lock_key >> 32, "lo": self.lock_key & 0xFFFFFFFF})
        require(lock is True, "OFFLINE_OPERATOR_LOCK_LOST")
        db = c.execute(text("""
            SELECT oid::bigint, datallowconn FROM pg_database WHERE datname=:name
        """), {"name": self.name}).one_or_none()
        require(db is not None and db[0] == self.target_id.database_oid,
                "OFFLINE_DATABASE_CHANGED")
        require(db[1] is expected_open, "OFFLINE_ADMISSION_STATE_CHANGED")
        require(c.scalar(text("SHOW track_activities")) == "on",
                "OFFLINE_ACTIVITY_TRACKING_REQUIRED")
        require(c.scalar(text("SHOW max_prepared_transactions")) == "0",
                "OFFLINE_PREPARED_TRANSACTIONS_ENABLED")
        require(c.scalar(text("""
            SELECT count(*) FROM pg_prepared_xacts WHERE database=:name
        """), {"name": self.name}) == 0, "OFFLINE_PREPARED_TRANSACTIONS_PRESENT")
        rows = c.execute(text("""
            SELECT pid, backend_start, backend_type, state
            FROM pg_stat_activity WHERE datid=:oid ORDER BY pid
        """), {"oid": self.target_id.database_oid}).all()
        require(len(rows) == 1, "OFFLINE_OTHER_BACKENDS_PRESENT")
        own = rows[0]
        require(own[0] == self.target_id.pid and own[1] == self.target_id.backend_start
                and own[2] == "client backend" and own[3] not in (None, "disabled"),
                "OFFLINE_TARGET_BACKEND_CHANGED")
        database = {"system_id": self.target_id.system_id, "database": self.name,
                    "oid": self.target_id.database_oid}
        receipt = {"admission_open": expected_open, "other_backends": 0,
                   "prepared_transactions": 0, "pinned_backend": True,
                   "database_sha256": sha256(json.dumps(
                       database, sort_keys=True, separators=(",", ":")).encode()).hexdigest()}
        self.observations.append(receipt)
        return receipt

    def close_admission(self):
        require(self.state == "PREPARED" and not self.target.in_transaction(),
                "OFFLINE_STATE_REFUSED")
        self._observe(expected_open=True)
        self.state = "CLOSING"
        # A refusal or ambiguous result leaves admission closed for explicit
        # reconciliation. No finally block reopens the database.
        self.control.exec_driver_sql(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS false")
                                     .format(sql.Identifier(self.name)).as_string())
        self._observe(expected_open=False)
        self.state = "HELD"

    def verify(self):
        require(self.state == "HELD", "OFFLINE_NOT_HELD")
        return self._observe(expected_open=False)

    @contextmanager
    def transaction(self):
        self.verify()
        require(not self.target.in_transaction(), "OFFLINE_TARGET_TRANSACTION_OPEN")
        try:
            with self.target.begin():
                require(identity(self.target) == self.target_id, "OFFLINE_TARGET_CHANGED")
                self.target.exec_driver_sql("SET LOCAL lock_timeout='1500ms'")
                self.target.exec_driver_sql("SET LOCAL statement_timeout='20000ms'")
                yield self.target
                self.verify()
            # Observe exclusion after the actual commit.
            self.verify()
        except BaseException:
            self.state = "UNCONFIRMED"
            raise

    def reopen_after_reconciliation(self):
        require(not self.target.in_transaction(), "OFFLINE_TARGET_TRANSACTION_OPEN")
        self.verify()
        self.state = "REOPENING"
        self.control.exec_driver_sql(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS true")
                                     .format(sql.Identifier(self.name)).as_string())
        receipt = self._observe(expected_open=True)
        self.state = "REOPENED"
        return receipt

    def verify_reopened(self):
        """Read-only confirmation on the same still-pinned CI connections."""
        require(self.state == "REOPENED", "OFFLINE_REOPEN_NOT_CONFIRMED")
        return self._observe(expected_open=True)
