"""Standalone native voice transport. No Docker socket, DB, or provider key logs."""
import os
from pathlib import Path

from aiohttp import web
from live_transport import build_app


def main():
    if os.environ.get("ANDY_LIVE_ENABLED") != "1":
        raise SystemExit("ANDY_LIVE_DISABLED")
    credential_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if not credential_dir:
        raise SystemExit("PROVIDER_CREDENTIAL_UNAVAILABLE")
    key = (Path(credential_dir) / "openai-api-key").read_text().strip()
    if not key or len(key) > 4096 or any(c.isspace() for c in key):
        raise SystemExit("PROVIDER_CREDENTIAL_INVALID")
    web.run_app(
        build_app(api_key=key, max_sessions=8),
        host="127.0.0.1", port=8133, access_log=None,
        print=None, shutdown_timeout=70,
    )


if __name__ == "__main__":
    main()
