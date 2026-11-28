"""Compile a bounded contextual addition to the existing Apache vhost.

No reload, installation, network connection or credential generation. The
operational executor installs the reviewed output only in an authorized window.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit


MARKER = "# ANDY_EXISTING_CONTEXT_V1"
FINAL_REFUSAL = "    # Every other path/method is rejected here and never reaches the API."
PATHS = ("/api/v1/client/context/query", "/api/v1/context/source-consent/scope/enroll",
         "/api/v1/context/source-consent/grant", "/api/v1/context/source-consent/revoke")


def render(original: str, gateway_key: bytes) -> str:
    if (not isinstance(gateway_key, bytes) or not re.fullmatch(rb"[0-9a-f]{64}", gateway_key)
            or original.count(FINAL_REFUSAL) != 1 or original.count("</VirtualHost>") != 1
            or MARKER in original or any(path in original for path in PATHS)
            or not re.search(r"RewriteCond %\{QUERY_STRING\} \.\+\s+RewriteRule \^ - \[R=404,END\]", original)):
        raise ValueError("EXISTING_GATEWAY_BASELINE_INVALID")
    targets = set(re.findall(
        r"RewriteRule \^/api/v1/client/commands\$ (https?://[^/\s]+)/api/v1/client/commands \[P,END,",
        original,
    ))
    if len(targets) != 1:
        raise ValueError("EXISTING_GATEWAY_TARGET_INVALID")
    target = targets.pop()
    url = urlsplit(target)
    if not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("EXISTING_GATEWAY_TARGET_INVALID")
    # Preserve the complete old allowlist/default deny and upstream. Nothing is
    # exposed by adding a prefix ProxyPass or accepting arbitrary subpaths.
    lines = ["    " + MARKER, "    RequestHeader unset X-Andy-Context-Gateway early"]
    for path in PATHS:
        limit = 8192 if path.endswith("/query") else 4096
        pattern = "^" + re.escape(path) + "$"
        lines.extend([
            f"    RewriteCond %{{REQUEST_URI}} {pattern}",
            "    RewriteCond %{REQUEST_METHOD} !^POST$",
            "    RewriteRule ^ - [R=404,END]",
            f"    RewriteCond %{{REQUEST_URI}} {pattern}",
            "    RewriteCond %{HTTP:Transfer-Encoding} .+ [NC]",
            "    RewriteRule ^ - [R=411,END]",
            f"    RewriteCond %{{REQUEST_URI}} {pattern}",
            "    RewriteCond %{HTTP:Content-Length} !^[0-9]+$",
            "    RewriteRule ^ - [R=411,END]",
            "    RewriteCond %{REQUEST_METHOD} ^POST$",
            f"    RewriteRule {pattern} {target}{path} [P,END,E=CLIENT_API_ROUTE:context]",
            f'    <LocationMatch "{pattern}">',
            f"        LimitRequestBody {limit}",
            "        RequestHeader unset X-Andy-Context-Gateway",
            f'        RequestHeader set X-Andy-Context-Gateway "{gateway_key.decode("ascii")}"',
            '        Header always set Cache-Control "no-store"',
            "    </LocationMatch>",
        ])
    return original.replace(FINAL_REFUSAL, "\n".join(lines) + "\n\n" + FINAL_REFUSAL)


def prepare(source: Path, key_file: Path, output: Path):
    def private_read(path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if info.st_mode & 0o077 or info.st_uid not in (0, os.geteuid()):
                raise ValueError("EXISTING_GATEWAY_PRIVATE_FILE_REQUIRED")
            return stream.read(1024 * 1024 + 1)
    key = private_read(key_file).strip()
    before = source.read_bytes()
    if len(before) > 1024 * 1024:
        raise ValueError("EXISTING_GATEWAY_BASELINE_INVALID")
    after = render(before.decode(), key).encode()
    # Exclusive creation: never replace either a live file or a prior package.
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(after)
        stream.flush()
        os.fsync(stream.fileno())
    return {"before_sha256": sha256(before).hexdigest(), "after_sha256": sha256(after).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--key-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.source, args.key_file, args.output), sort_keys=True))
    except Exception:
        raise SystemExit("EXISTING_GATEWAY_PREPARATION_REFUSED") from None
