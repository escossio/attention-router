"""Prepare exclusive local M2 material; never provision services or contact providers.

Run only from a published, reviewed commit. The destination must be new, outside
every Git checkout, and on protected local storage. Existing material is never
overwritten: the lab signer must survive both onboarding and scoped APK builds.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess


def write_private(path, value):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(value)


def prepare(destination, hostname):
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{1,251})[a-z0-9]", hostname) or any(
        not label or len(label) > 63 or label.startswith("-") or label.endswith("-")
        for label in hostname.split(".")
    ) or "." not in hostname:
        raise ValueError("EXPLICIT_LAB_HOSTNAME_REQUIRED")
    destination = Path(destination).absolute()
    if any(parent.is_symlink() for parent in [destination, *destination.parents]):
        raise ValueError("SYMLINK_DESTINATION_FORBIDDEN")
    if any((parent / ".git").exists() for parent in destination.parents):
        raise ValueError("DESTINATION_MUST_BE_OUTSIDE_GIT")
    if not destination.parent.is_dir():
        raise ValueError("EXISTING_PRIVATE_PARENT_REQUIRED")
    if destination.parent.stat().st_mode & 0o077:
        raise ValueError("PRIVATE_PARENT_REQUIRED")
    if not shutil.which("keytool"):
        raise ValueError("LOCAL_KEYTOOL_REQUIRED")
    # Exclusive mkdir also refuses a previous partial run. Do not silently rotate.
    previous_umask = os.umask(0o077)
    try:
        destination.mkdir(mode=0o700)
        token = secrets.token_hex(16)
        database = f"andy_memory_m1_{token}"
        roles = {
            name: {"name": f"m1_{name}_{token[:12]}", "password": secrets.token_urlsafe(36)}
            for name in ("issuer", "reader")
        }
        credentials = {"database": database, "roles": roles}
        write_private(destination / "provisioning.json", json.dumps(credentials, indent=2) + "\n")
        write_private(destination / "db-password", secrets.token_urlsafe(36) + "\n")
        config = {
            "environment": "M2_SYNTHETIC_DEVICE",
            "lab_admin_secret": secrets.token_urlsafe(36),
            "lab_ingress_secret": secrets.token_urlsafe(36),
            "google_audience": "",
            "allowed_subjects": [],
        }
        for kind, role in roles.items():
            config[f"{kind}_dsn"] = (
                f"postgresql+psycopg://{role['name']}:{role['password']}@/{database}?host=/socket"
            )
        write_private(destination / "config.json", json.dumps(config, indent=2) + "\n")
        routing = {
            "ingress": [
                {"hostname": hostname, "path": "^/api/v1/.*",
                 "service": "unix:/run/andy-memory-m2/http/app.sock",
                 "originRequest": {"connectTimeout": "3s", "httpHostHeader": hostname}},
                {"service": "http_status:404"},
            ],
            "warp-routing": {"enabled": False},
        }
        write_private(destination / "tunnel-routing.json", json.dumps(routing, indent=2) + "\n")
        # POST this ONE rule to the zone's custom-rules entrypoint. Never PUT a
        # replacement ruleset, and never start a connector before block-all exists.
        rule = {"action": "block", "enabled": True, "description": "Andy M2 lab hold",
                "expression": f'(http.host eq "{hostname}")'}
        write_private(destination / "cloudflare-block-rule.json", json.dumps(rule, indent=2) + "\n")
        password_path = destination / "lab-signing-password"
        write_private(password_path, secrets.token_urlsafe(36) + "\n")
        keystore = destination / "lab-signing.p12"
        common = ["-keystore", str(keystore), "-storepass:file", str(password_path), "-alias", "andy-memory-lab"]
        # File references, not secret values, enter argv. Capture tool diagnostics:
        # a failed preparation is preserved for inspection, never printed wholesale.
        subprocess.run(
            ["keytool", "-genkeypair", *common, "-storetype", "PKCS12", "-keyalg", "RSA",
             "-keysize", "3072", "-sigalg", "SHA256withRSA", "-validity", "3650",
             "-dname", "CN=Andy Memory Lab,O=Andy Experimental", "-noprompt"],
            check=True, capture_output=True, timeout=30,
        )
        cert = destination / "lab-signing.der"
        subprocess.run(
            ["keytool", "-exportcert", *common, "-file", str(cert)],
            check=True, capture_output=True, timeout=15,
        )
        certificate = cert.read_bytes()
        receipt = {
            "status": "PRIVATE_MATERIAL_PREPARED_NOT_ACTIVATED",
            "package": "io.github.escossio.andy.lab",
            "signer_sha1": hashlib.sha1(certificate, usedforsecurity=False).hexdigest(),
            "signer_sha256": hashlib.sha256(certificate).hexdigest(),
            "key_algorithm": "RSA-3072",
            "pending": ["RESTRICTED_CLOUDFLARE_TUNNEL_AND_EDGE_TLS", "DEDICATED_GOOGLE_CLIENTS",
                        "APPROVED_GOOGLE_SUBJECT", "AUTHORIZED_DATABASE_PROVISIONING",
                        "NETWORK_ISOLATION_PROOF", "CONFIGURED_SIGNED_APK"],
        }
        write_private(destination / "receipt.json", json.dumps(receipt, indent=2) + "\n")
        return receipt
    finally:
        os.umask(previous_umask)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--hostname", required=True)
    arguments = parser.parse_args()
    try:
        print(json.dumps(prepare(arguments.destination, arguments.hostname), indent=2))
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("PREPARATION_REFUSED_OR_INCOMPLETE: inspect protected destination; never overwrite") from None
