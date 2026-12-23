"""Shared Linux process evidence for CHAT/CONSOLE and native containment.

The legacy visual process list is deliberately separate from identity proof.
"""
import hashlib
from pathlib import Path
import re
import subprocess


def process_rows():
    """Existing console source; failure is None, not an empty process list."""
    try:
        result = subprocess.run(["ps", "-eo", "pid=,ppid=,etimes=,args="],
                                capture_output=True, text=True, timeout=.8, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    rows = {}
    for line in result.stdout.splitlines():
        match = re.match(r"\s*(\d+)\s+(\d+)\s+(\d+)\s+(.+)$", line)
        if not match:
            return None
        pid, ppid, elapsed = map(int, match.group(1, 2, 3))
        rows[pid] = (ppid, elapsed, match.group(4))
    return rows


def host_boot():
    """Private correlation only: never serialize host/boot to MGMT."""
    host = Path("/etc/machine-id").read_text().strip()
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if not re.fullmatch("[0-9a-f]{32}", host) or not re.fullmatch("[0-9a-f-]{36}", boot):
        raise ValueError("host_identity_unavailable")
    return hashlib.sha256(host.encode()).hexdigest(), boot


def process_identity(pid):
    """PID plus kernel creation ticks, session and host/boot; no argv."""
    if type(pid) is not int or pid <= 0:
        raise ValueError("pid")
    host, boot = host_boot()
    raw = Path(f"/proc/{pid}/stat").read_text()
    prefix, fields = raw.rsplit(") ", 1)
    values = fields.split()
    if int(prefix.split(" ", 1)[0]) != pid or len(values) < 20 or values[0] in ("Z", "X"):
        raise ValueError("process_identity_unavailable")
    if host_boot() != (host, boot):
        raise ValueError("boot_changed")
    return {"host": host, "boot": boot, "pid": pid,
            "start_ticks": int(values[19]), "session": int(values[3])}
