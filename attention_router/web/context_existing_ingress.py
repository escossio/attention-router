"""Explicit admission through the existing gateway; never impersonates loopback.

This authenticates the gateway hop only. ClientSession, OWNER, source consent,
epoch and the final disclosure fence still authenticate each operation. The
private process retains its original loopback-only policy.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import stat

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


HEADER = b"x-andy-context-gateway"
PROFILE_FILE = Path("/run/secrets/context_existing_api")
QUERY_PATH = "/api/v1/client/context/query"
CONSENT_PREFIX = "/api/v1/context/source-consent"
PATHS = frozenset({QUERY_PATH, *(CONSENT_PREFIX + p for p in ("/scope/enroll", "/grant", "/revoke"))})


def _reject():
    return ValueError("CONTEXT_EXISTING_INGRESS_INVALID")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _reject()
        result[key] = value
    return result


@dataclass(frozen=True)
class ExistingApiAdmission:
    proxy_ip: str
    server_ip: str
    server_port: int
    expires_at: datetime
    gateway_key: bytes = field(repr=False)

    @classmethod
    def load(cls, path=PROFILE_FILE):
        """Read only an explicitly mounted private file; never create credentials."""
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, os.geteuid())
                        or stat.S_IMODE(info.st_mode) & 0o077):
                    raise _reject()
                raw = stream.read(4097)
            if not 0 < len(raw) <= 4096:
                raise _reject()
            value = json.loads(raw, object_pairs_hook=_unique)
            if set(value) != {"version", "proxy_ip", "server_ip", "server_port", "expires_at", "gateway_key"}:
                raise _reject()
            if type(value["version"]) is not int or value["version"] != 1:
                raise _reject()
            if type(value["server_port"]) is not int or not 1 <= value["server_port"] <= 65535:
                raise _reject()
            for name in ("proxy_ip", "server_ip"):
                address = ip_address(value[name])
                if address.is_unspecified or address.is_multicast or str(address) != value[name]:
                    raise _reject()
            deadline = datetime.fromisoformat(value["expires_at"])
            now = datetime.now(UTC)
            if deadline.utcoffset() is None or not now < deadline <= now + timedelta(hours=24):
                raise _reject()
            if not isinstance(value["gateway_key"], str) or not re.fullmatch(r"[0-9a-f]{64}", value["gateway_key"]):
                raise _reject()
            return cls(value["proxy_ip"], value["server_ip"], value["server_port"], deadline,
                       value["gateway_key"].encode("ascii"))
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            raise _reject() from None

    def __call__(self, scope):
        # Uvicorn must run with --no-proxy-headers. The package executor verifies
        # this command. Forwarded headers, Host and client-supplied IPs grant nothing.
        if (datetime.now(UTC) >= self.expires_at or scope.get("type") != "http"
                or scope.get("method") != "POST" or scope.get("path") not in PATHS
                or scope.get("query_string", b"") or scope.get("root_path", "")
                or (scope.get("client") or (None,))[0] != self.proxy_ip
                or tuple(scope.get("server") or ()) != (self.server_ip, self.server_port)):
            return False
        headers = [value for key, value in scope.get("headers", ()) if key.lower() == HEADER]
        return len(headers) == 1 and compare_digest(headers[0], self.gateway_key)


def existing_reader_url(raw, role, existing_database):
    """Use the already deployed PostgreSQL transport, with a restricted principal.

    No arbitrary host, database, socket, connection options or fallback. Existing
    TLS settings are preserved exactly; the private Unix-only profile is separate.
    """
    try:
        target, baseline = make_url(raw.decode().strip()), make_url(existing_database)
        if (target.drivername != "postgresql+psycopg" or baseline.drivername != target.drivername
                or not baseline.host or not baseline.database
                or target.username != role or not target.password
                or target.host != baseline.host or target.database != baseline.database
                or (target.port or 5432) != (baseline.port or 5432)
                or dict(target.query) != dict(baseline.query)
                or not set(target.query) <= {"sslmode", "sslrootcert", "sslcert", "sslkey"}):
            raise ValueError
        return target
    except (ValueError, TypeError, UnicodeError, ArgumentError):
        raise ValueError("CONTEXT_EXISTING_DATABASE_INVALID") from None
