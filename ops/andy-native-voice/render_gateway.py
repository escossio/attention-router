"""Render only two exact voice routes against the current reviewed gateway.
Preparation only: no live file updates, reloads, credential reads or network calls.
"""
from pathlib import Path
from hashlib import sha256
import argparse
import json
import os
import re
from urllib.parse import urlsplit

MARKER = "# ANDY_NATIVE_VOICE_V1"
DENY = "    # Every other path/method is rejected here and never reaches the API."
GET_COMMAND = "    RewriteCond %{REQUEST_URI} !^/api/v1/client/commands$"
DRAFT = "/api/v1/client/commands/transcribe"
LIVE = "/api/v1/client/live"
CAP = 4 * 1024 * 1024


def render(original: str, *, live_port: int = 8133) -> str:
    if (
        original.count(DENY) != 1 or original.count(GET_COMMAND) != 1
        or original.count("</VirtualHost>") != 1
        or MARKER in original or DRAFT in original or LIVE in original
        or not re.search(r"RewriteCond %{QUERY_STRING} \.\+\s+RewriteRule \^ - \[R=404,END\]", original)
        or type(live_port) is not int or not 1024 <= live_port <= 65535
    ):
        raise ValueError("GATEWAY_BASELINE_INVALID")
    targets = set(re.findall(
        r"RewriteRule \^/api/v1/client/commands\$ (https?://[^/\s]+)/api/v1/client/commands \[P,END,",
        original,
    ))
    if len(targets) != 1:
        raise ValueError("GATEWAY_TARGET_INVALID")
    target = targets.pop()
    parsed = urlsplit(target)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("GATEWAY_TARGET_INVALID")
    original = original.replace(GET_COMMAND, GET_COMMAND + "\n"
        + "    RewriteCond %{REQUEST_URI} !^" + LIVE + "$", 1)
    rules = f"""    {MARKER}
    # Existing ClientSession authority and maintenance admission remain in the Client API.
    RewriteCond %{{REQUEST_METHOD}} ^POST$
    RewriteCond %{{REQUEST_URI}} ^{DRAFT}$
    RewriteCond %{{HTTP:Content-Length}} >{CAP}
    RewriteRule ^ - [R=413,END]
    RewriteCond %{{REQUEST_METHOD}} ^POST$
    RewriteRule ^{DRAFT}$ {target}{DRAFT} [P,END,E=CLIENT_API_ROUTE:voice-draft]

    # Exact native WebSocket upgrade only; no browser cookies or arbitrary proxy.
    RewriteCond %{{REQUEST_METHOD}} ^GET$
    RewriteCond %{{HTTP:Upgrade}} ^websocket$ [NC]
    RewriteCond %{{HTTP:Connection}} (^|,)[[:space:]]*upgrade[[:space:]]*(,|$) [NC]
    RewriteCond %{{HTTP:Transfer-Encoding}} ^$
    RewriteCond %{{HTTP:Content-Length}} ^(0)?$
    RewriteRule ^{LIVE}$ ws://127.0.0.1:{live_port}{LIVE} [P,END,E=CLIENT_API_ROUTE:native-live]

    <LocationMatch "^{
DRAFT}$">
        LimitRequestBody {CAP}
        Header always set Cache-Control "no-store"
    </LocationMatch>
    <LocationMatch "^{LIVE}$">
        LimitRequestBody 1024
        Header always set Cache-Control "no-store"
    </LocationMatch>

"""
    return original.replace(DENY, rules + DENY, 1)


def prepare(source: Path, output: Path):
    before = source.read_bytes()
    if len(before) > 1024 * 1024:
        raise ValueError("GATEWAY_BASELINE_INVALID")
    after = render(before.decode()).encode()
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(after)
        stream.flush()
        os.fsync(stream.fileno())
    return {"before_sha256": sha256(before).hexdigest(), "after_sha256": sha256(after).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.output), sort_keys=True))
