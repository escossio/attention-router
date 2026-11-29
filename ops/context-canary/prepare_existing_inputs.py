"""Prepare private existing-API inputs; never provision roles, reload or deploy."""

import argparse
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import runpy
from secrets import token_hex
import stat
import subprocess
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
GATE_ACCESS = runpy.run_path(str(Path(__file__).with_name("existing_gate_access.py")))


def require(value):
    if not value:
        raise ValueError("EXISTING_INPUTS_REFUSED")


def private_read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and not stat.S_IMODE(info.st_mode) & 0o077)
        value = stream.read(1024 * 1024 + 1)
        require(0 < len(value) <= 1024 * 1024)
        return value


def command(args):
    result = subprocess.run(args, capture_output=True, check=False, timeout=30)
    require(result.returncode == 0)
    return result.stdout


def write(path, value):
    data = value if isinstance(value, bytes) else (json.dumps(value, sort_keys=True) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def restricted_dsns(database, scope):
    """Change credentials only, retaining exactly the existing PostgreSQL transport."""
    baseline = make_url(database)
    require(baseline.drivername == "postgresql+psycopg" and baseline.host and baseline.database
            and set(baseline.query) <= {"sslmode", "sslrootcert", "sslcert", "sslkey"})
    names = runpy.run_path(str(ROOT / "ops/context-canary/existing_context_authority.py"))["role_names"](
        {"tenant_id": scope["tenant"], "owner_id": scope["owner"], "account": scope["account"]})
    return {name: baseline.set(username=role, password=token_hex(32)).render_as_string(hide_password=False).encode()
            for name, role in zip(("context_reader_dsn", "context_consent_writer_dsn"), names, strict=True)}


def prepare(*, scope_file, start_file, existing_api, gateway_apache, gate_directory, output,
            runner=command, now=None, gate_uid=10001, gate_gid=None, gate_allowed_uids=None):
    scope = json.loads(private_read(scope_file))
    require(isinstance(scope, dict) and set(scope) == {"tenant", "owner", "binding", "account"}
            and all(isinstance(v, str) and 0 < len(v) <= 256 and not any(ord(c) < 32 for c in v)
                    for v in scope.values()))
    start = private_read(start_file).decode().strip()
    require(datetime.fromisoformat(start).utcoffset() is not None)
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", existing_api))
    gate_directory, output, gateway_apache = map(Path, (gate_directory, output, gateway_apache))
    require(all(path.is_absolute() and path == path.resolve() for path in (gate_directory, output, gateway_apache)))
    require(not output.exists())
    gate_package = {"gate_directory": str(gate_directory), "gate_uid": gate_uid,
                    "gate_gid": gate_gid, "gate_allowed_uids": gate_allowed_uids}
    gate_policy = GATE_ACCESS["policy"](gate_package)
    if gate_directory.exists():
        GATE_ACCESS["validate_directory"](gate_directory, gate_policy)
    live, = json.loads(runner(["docker", "inspect", existing_api]))
    require(live["State"]["Running"] and not live["State"].get("Paused"))
    environment = dict(item.split("=", 1) for item in live["Config"]["Env"])
    require(environment.get("APP_ENV") in {"production", "private"}
            and environment.get("CLIENT_SESSION_ENABLED", "").lower() == "true")
    dsns = restricted_dsns(environment["DATABASE_URL"], scope)
    original = gateway_apache.read_text()
    targets = set(re.findall(
        r"RewriteRule \^/api/v1/client/commands\$ (https?://[^/\s]+)/api/v1/client/commands \[P,END,", original))
    require(len(targets) == 1)
    upstream = urlsplit(targets.pop())
    server_ip = str(ip_address(upstream.hostname))
    server_port = upstream.port or (443 if upstream.scheme == "https" else 80)
    # Existing direct bridge transport only: refuse to guess through host NAT.
    require(server_ip in {network.get("IPAddress") for network in live["NetworkSettings"]["Networks"].values()})
    routes = json.loads(runner(["ip", "-j", "route", "get", server_ip]))
    require(len(routes) == 1)
    proxy_ip = str(ip_address(routes[0]["prefsrc"]))
    require(not ip_address(proxy_ip).is_unspecified and not ip_address(proxy_ip).is_multicast)
    gateway_key = token_hex(32).encode()
    renderer = runpy.run_path(str(ROOT / "ops/context-canary/existing_gateway.py"))["render"]
    candidate = renderer(original, gateway_key).encode()
    deadline = (now or datetime.now(UTC)) + timedelta(hours=24)
    profile = {"version": 1, "proxy_ip": proxy_ip, "server_ip": server_ip, "server_port": server_port,
               "expires_at": deadline.isoformat(), "gateway_key": gateway_key.decode()}
    output.mkdir(mode=0o700)
    (output / "epoch").mkdir(mode=0o700)
    files = {**dsns, "context_epoch_key": token_hex(32).encode(),
             "context_existing_api": (json.dumps(profile) + "\n").encode()}
    for name, data in files.items():
        write(output / name, data)
    write(output / "gateway-on.conf", candidate)
    write(output / "gateway.json", {"source": str(gateway_apache), "candidate": str(output / "gateway-on.conf")})
    changes = {"environment": {
        "APP_ENV": "production",
        "COGNITIVE_RUNTIME_CANARY_TENANT_ID": scope["tenant"],
        "PERSISTENT_MEMORY_CANARY_BINDING_ID": scope["binding"],
        "STAGED_CONTEXT_CANARY_OWNER_ID": scope["owner"],
        "STAGED_CONTEXT_CANARY_SOURCE_ACCOUNT": scope["account"],
        "CONTEXT_EPOCH_AUTHORITY_ID": "andy-existing-api-" + token_hex(16),
        "CONTEXT_EPOCH_ENVIRONMENT": "production", "OWNER_DIRECT_TEXT_START_AT": start,
        "OWNER_DIRECT_TEXT_INGRESS_PROFILE": "existing_api",
        **GATE_ACCESS["environment"](gate_package, directory="/run/andy-maintenance"),
        # Desired ON candidate only. The runtime packager separately seals OFF
        # with all flags false, and installs that before authorized activation.
        "OWNER_DIRECT_TEXT_QUERY_ENABLED": "true", "STAGED_CONTEXT_PRIVATE_CANARY_ENABLED": "true",
        "CONTEXT_SOURCE_CONSENT_API_ENABLED": "true", "CONTEXT_EPOCH_AUTHORITY_CANARY_ENABLED": "true",
    }, "volumes": [{"source": str(output / name), "target": "/run/secrets/" + name, "read_only": True}
                   for name in files] + [{"source": str(output / "epoch"), "target": "/run/context-epoch", "read_only": False}]}
    write(output / "changes.json", changes)
    receipt = {"version": 1, "status": "PREPARED_NO_OPERATIONAL_MUTATION", "api_id": live["Id"],
               "api_image": live["Image"], "gate_directory": str(gate_directory),
               "gateway_before_sha256": sha256(original.encode()).hexdigest(),
               "expires_at": profile["expires_at"]}
    write(output / "receipt.json", receipt)
    return {"status": receipt["status"], "expires_at": receipt["expires_at"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("scope-file", "start-file", "existing-api", "gateway-apache", "gate-directory", "output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--gate-uid", type=int, default=10001)
    parser.add_argument("--gate-gid", type=int)
    parser.add_argument("--gate-allowed-uids", type=lambda value: [int(uid) for uid in value.split(",")])
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(**vars(args)), sort_keys=True))
    except Exception:
        raise SystemExit("EXISTING_INPUTS_PREPARATION_REFUSED") from None


if __name__ == "__main__":
    main()
