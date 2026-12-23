#!/usr/bin/env python3
"""LAN-only live compute supervisor for AGT and distributed CI workers."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any
from urllib.parse import parse_qsl, urlsplit

try:
    from linux_processes import process_rows
except ModuleNotFoundError:
    # Source checkout; install.sh copies the canonical module beside server.py.
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "github-orchestrator"))
    from linux_processes import process_rows

from investigator_observability import sample_investigator_activity
from context_performance import context_performance
from orchestrator_observability import read_snapshot
from tcpbrain_observability import sample_tcpbrain
from message_tracing import sample_message_traces
from ar1001_observability import cached_sample
from transport_observability import sample_transport_observability


PROJECT_DIR = Path(__file__).resolve().parent
LOG_ROOT = Path(os.environ.get("ANDY_OPS_CI_LOG_ROOT", "/var/log/andy-ci"))
TOOL_HISTORY = Path(os.environ.get("ANDY_OPS_TOOL_HISTORY", str(Path.home() / ".claude-server-commander" / "tool-history.jsonl")))
LISTEN_ADDRESS = os.environ.get("ANDY_OPS_LISTEN_ADDRESS", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("ANDY_OPS_LISTEN_PORT", "18121"))
POLL_SECONDS = float(os.environ.get("ANDY_OPS_POLL_SECONDS", "1.5"))
SSH_TIMEOUT = float(os.environ.get("ANDY_OPS_SSH_TIMEOUT", "1.2"))


def _observability_url(name: str) -> str | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    if raw in {"/observability/goaccess/", "/observability/dozzle/"}:
        return raw
    parsed = urlsplit(raw)
    if (parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.username or parsed.password
            or not re.fullmatch(r"[A-Za-z0-9.:-]+", parsed.hostname or "")
            or any(re.search(r"(?i)(token|password|secret|api.key|authorization)", key)
                   for key, _ in parse_qsl(parsed.query))):
        return None
    return raw if parsed.query else raw.rstrip("/") + "/"


GOACCESS_URL = _observability_url("ANDY_OPS_GOACCESS_URL")
DOZZLE_URL = _observability_url("ANDY_OPS_DOZZLE_URL")
NETWORK_OSI_URL = _observability_url("ANDY_OPS_NETWORK_OSI_URL")
FLOW_E2E_URL = _observability_url("ANDY_OPS_FLOW_E2E_URL")
LIVE_MESSAGE_URL = _observability_url("ANDY_OPS_LIVE_MESSAGE_URL")
OBSERVABILITY_CONFIG = {
    "goaccess_url": GOACCESS_URL,
    "dozzle_url": DOZZLE_URL,
    "network_osi_url": NETWORK_OSI_URL,
    "flow_e2e_url": FLOW_E2E_URL,
    "live_message_url": LIVE_MESSAGE_URL,
}
FRAME_SOURCES = sorted(
    {
        f"{parsed.scheme}://{parsed.netloc}"
        for value in OBSERVABILITY_CONFIG.values()
        if value and urlsplit(value).netloc
        for parsed in [urlsplit(value)]
    }
)

NODES = {
    "agt": {"label": "AGT", "role": "CONTROL PLANE", "host": None},
    "ci01": {"label": "CI01", "role": "Physical Worker", "host": os.environ.get("ANDY_OPS_CI01_HOST", "").strip()},
    "ci02": {"label": "CI02", "role": "WORKER", "host": os.environ.get("ANDY_OPS_CI02_HOST", "ci02")},
    "ci03": {"label": "CI03", "role": "KVM Virtualized Worker", "host": os.environ.get("ANDY_OPS_CI03_HOST", "ci03")},
    "ci04": {"label": "CI04", "role": "KVM Virtualized Worker", "host": os.environ.get("ANDY_OPS_CI04_HOST", "").strip()},
}

REMOTE_SNAPSHOT = r"""
printf '__IDENTITY__\n'
cat /proc/sys/kernel/random/boot_id
printf '__PROC__\n'
grep -E '^cpu[0-9]* ' /proc/stat
printf '__MEM__\n'
grep -E '^Mem(Total|Available):' /proc/meminfo || true
printf '__TEMP__\n'
for f in /sys/class/hwmon/hwmon*/temp*_input; do
  [ -r "$f" ] || continue
  d="$(dirname "$f")"
  name="$(cat "$d/name" 2>/dev/null || basename "$d")"
  value="$(cat "$f" 2>/dev/null || true)"
  metric="$(basename "$f")"
  label="$(cat "${f%_input}_label" 2>/dev/null || true)"
  printf '%s|%s|%s|%s\n' "$name" "$metric" "$label" "$value"
done
printf '__TASK__\n'
ps -eo pid=,etimes=,args= | grep -E 'andy-ci-(run|distributed|reprofile)|python[0-9.]* -m pytest|pytest -q|node --test' | grep -v -E 'grep -E|andy-ops-panel' | head -20 || true
"""

_state_lock = threading.Lock()
_state: dict[str, Any] = {"generated_at": None, "nodes": [], "dispatch": None, "recent": []}
_cpu_prev: dict[str, dict[str, tuple[int, int]]] = {}
_last_sample_at: dict[str, str] = {}


def _run_snapshot(host: str | None) -> str:
    if host is None:
        cmd = ["bash", "-lc", REMOTE_SNAPSHOT]
    else:
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            f"ConnectTimeout={max(1, int(SSH_TIMEOUT))}",
            host,
            REMOTE_SNAPSHOT,
        ]
    result = subprocess.run(
        cmd,
        check=False,
        capture_output=True,
        text=True,
        timeout=max(2.0, SSH_TIMEOUT + 0.8),
    )
    if result.returncode != 0:
        raise RuntimeError("snapshot unavailable")
    return result.stdout


def _sections(raw: str) -> dict[str, list[str]]:
    sections = {"IDENTITY": [], "PROC": [], "MEM": [], "TEMP": [], "TASK": []}
    current: str | None = None
    for line in raw.splitlines():
        if line == "__IDENTITY__":
            current = "IDENTITY"
            continue
        if line == "__PROC__":
            current = "PROC"
            continue
        if line == "__MEM__":
            current = "MEM"
            continue
        if line == "__TEMP__":
            current = "TEMP"
            continue
        if line == "__TASK__":
            current = "TASK"
            continue
        if current:
            sections[current].append(line)
    return sections


def _parse_cpu(lines: list[str]) -> dict[str, tuple[int, int]]:
    parsed: dict[str, tuple[int, int]] = {}
    for line in lines:
        fields = line.split()
        if not fields or not fields[0].startswith("cpu"):
            continue
        try:
            values = [int(v) for v in fields[1:9]]
        except ValueError:
            continue
        while len(values) < 8:
            values.append(0)
        total = sum(values)
        idle = values[3] + values[4]
        parsed[fields[0]] = (total, idle)
    return parsed


def _usage(node_id: str, current: dict[str, tuple[int, int]]) -> tuple[float | None, list[float]]:
    previous = _cpu_prev.get(node_id)
    _cpu_prev[node_id] = current
    if not previous:
        return None, []

    values: dict[str, float] = {}
    for key, (total, idle) in current.items():
        old = previous.get(key)
        if not old:
            continue
        dt = total - old[0]
        di = idle - old[1]
        if dt <= 0:
            continue
        values[key] = round(max(0.0, min(100.0, ((dt - di) / dt) * 100.0)), 1)

    core_keys = sorted(
        (key for key in values if key != "cpu"),
        key=lambda key: int(key[3:]) if key[3:].isdigit() else 999,
    )
    return values.get("cpu"), [values[key] for key in core_keys]


def _memory(lines: list[str]) -> tuple[int | None, int | None]:
    values = {}
    for line in lines:
        match = re.fullmatch(r"(MemTotal|MemAvailable):\s+(\d+)\s+kB", line)
        if match:
            values[match[1]] = int(match[2]) * 1024
    total, available = values.get("MemTotal"), values.get("MemAvailable")
    if not total or available is None or not 0 <= available <= total:
        return None, None
    return total, available


def _temperature(lines: list[str]) -> tuple[float | None, str | None]:
    readings: list[tuple[int, float, str]] = []
    for line in lines:
        parts = line.split("|", 3)
        if len(parts) != 4:
            continue
        sensor, metric, label, raw = parts
        try:
            celsius = float(raw) / 1000.0
        except ValueError:
            continue
        if not 8.0 <= celsius <= 110.0:
            continue
        sensor_l = sensor.casefold()
        label_l = label.casefold()
        if sensor_l in {"radeon", "amdgpu", "nouveau"}:
            continue
        priority = 1
        if sensor_l == "acpitz":
            priority = 2
        if sensor_l in {"coretemp", "k10temp", "zenpower"}:
            priority = 3
        if any(key in label_l for key in ("package id", "tctl", "tdie", "cputin")):
            priority = 4
        source_label = label or metric
        readings.append((priority, celsius, f"{sensor}/{source_label}"))
    if not readings:
        return None, None
    priority = max(item[0] for item in readings)
    _, celsius, source = max(
        (item for item in readings if item[0] == priority),
        key=lambda item: item[1],
    )
    return round(celsius, 1), source


def _parse_task(lines: list[str], node_id: str) -> dict[str, Any] | None:
    candidates: list[tuple[int, int, str]] = []
    for line in lines:
        match = re.match(r"\s*(\d+)\s+(\d+)\s+(.+)$", line)
        if match:
            candidates.append((int(match.group(1)), int(match.group(2)), match.group(3)))

    patterns: list[tuple[str, re.Pattern[str]]] = []
    if node_id == "agt":
        patterns.extend([
            (
                "DISPATCH",
                re.compile(
                    r"andy-ci-distributed(?:-suite)?\s+"
                    r"(?:(attention-router|andy-android)\s+)?"
                    r"([0-9a-f]{40})\s+(\w+)"
                ),
            ),
            ("REPROFILE", re.compile(r"andy-ci-reprofile\s+([0-9a-f]{40})")),
        ])
    else:
        patterns.append(
            (
                "RUNNER",
                re.compile(
                    r"andy-ci-run\s+"
                    r"(?:(attention-router|andy-android)\s+)?"
                    r"([0-9a-f]{40})\s+(\w+)"
                ),
            )
        )

    for kind, pattern in patterns:
        for pid, elapsed, args in candidates:
            found = pattern.search(args)
            if not found:
                continue
            if kind in {"DISPATCH", "RUNNER"}:
                repository = found.group(1) or "attention-router"
                sha = found.group(2)
                suite = found.group(3)
            else:
                repository = "attention-router"
                sha = found.group(1)
                suite = "postgres-profile"
            return {
                "kind": kind,
                "pid": pid,
                "elapsed_seconds": elapsed,
                "repository": repository,
                "sha": sha,
                "sha_short": sha[:12],
                "suite": suite,
                "label": f"{repository} · {suite} · {sha[:12]}",
            }

    # Other local runners may bypass andy-ci-run entirely. Detect their real
    # test process without claiming a Codex/AGT assignment or inventing a SHA.
    for pid, elapsed, args in candidates:
        python_test = re.search(
            r"(?:^|[ /])python(?:[0-9]+(?:\.[0-9]+)*)?\s+-m\s+pytest(?:\s|$)",
            args,
        ) or re.search(r"(?:^|[ /])pytest(?:\s|$)", args)
        node_test = re.search(r"(?:^|[ /])node\s+--test(?:\s|$)", args)
        if python_test or node_test:
            suite = "node" if node_test else "pytest"
            return {
                "kind": "TEST_PROCESS_UNATTRIBUTED",
                "pid": pid,
                "elapsed_seconds": elapsed,
                "sha": None,
                "sha_short": None,
                "suite": suite,
                "label": f"Teste {suite} detectado · origem não atribuída",
            }
    return None


def _unavailable_node(node_id: str, cfg: dict[str, Any], state: str,
                      sample_ms: int | None = None) -> dict[str, Any]:
    # Never extrapolate a CPU delta over a failed probe or a restarted worker.
    _cpu_prev.pop(node_id, None)
    return {
        "id": node_id, "label": cfg["label"], "role": cfg["role"],
        "reachable": False, "state": state, "cpu_percent": None, "cores": [],
        "logical_cpus": None, "memory_total_bytes": None, "memory_available_bytes": None,
        "temperature_c": None, "temperature_source": None, "task": None,
        "sample_ms": sample_ms, "sampled_at": _last_sample_at.get(node_id),
    }


def _sample_node(node_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    host = cfg["host"]
    if node_id != "agt" and (
        not host or (node_id == "ci04" and any(
            host == other["host"] for name, other in NODES.items() if name != node_id
        ))
    ):
        return _unavailable_node(node_id, cfg, "UNKNOWN")
    try:
        parts = _sections(_run_snapshot(host))
        identities = parts["IDENTITY"]
        if len(identities) != 1 or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", identities[0]):
            return _unavailable_node(node_id, cfg, "UNKNOWN")
        counters = _parse_cpu(parts["PROC"])
        logical_cpus = sum(key[3:].isdigit() for key in counters if key.startswith("cpu"))
        if "cpu" not in counters or not logical_cpus:
            raise ValueError("CPU snapshot unavailable")
        cpu, cores = _usage(node_id, counters)
        memory_total, memory_available = _memory(parts["MEM"])
        temp, temp_source = _temperature(parts["TEMP"])
        task = _parse_task(parts["TASK"], node_id)
        sampled_at = datetime.now(timezone.utc).isoformat()
        _last_sample_at[node_id] = sampled_at
        return {
            "id": node_id, "label": cfg["label"], "role": cfg["role"],
            "reachable": True, "state": "RUNNING" if task else "IDLE",
            "cpu_percent": cpu, "cores": cores, "logical_cpus": logical_cpus,
            "memory_total_bytes": memory_total, "memory_available_bytes": memory_available,
            "temperature_c": temp, "temperature_source": temp_source, "task": task,
            "sample_ms": round((time.monotonic() - started) * 1000),
            "sampled_at": sampled_at,
            "_boot_identity": identities[0],  # internal only; removed before publication
        }
    except Exception:
        return _unavailable_node(node_id, cfg, "OFFLINE",
                                 round((time.monotonic() - started) * 1000))


def _reconcile_node_identities(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Equal kernel boot IDs indicate two samples of the same running host.
    # Quarantine every ambiguous alias instead of counting the host twice.
    # The ID never leaves this collector; it is not a worker credential.
    identities = [node.pop("_boot_identity", None) for node in nodes]
    result = []
    for node, identity in zip(nodes, identities):
        if node.get("reachable") and (not identity or identities.count(identity) != 1):
            node = _unavailable_node(node["id"], node, "UNKNOWN", node.get("sample_ms"))
        result.append(node)
    return result


def _worker_start_from_log(log_path: Path) -> str | None:
    # The CI runner writes CI_STARTED_AT before any test content. Read at most
    # its first 12 lines; never return any command line or private log text.
    if not log_path.is_file() or log_path.is_symlink():
        return None
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as stream:
            for _ in range(12):
                line = stream.readline()
                if not line:
                    break
                if not line.startswith("CI_STARTED_AT="):
                    continue
                timestamp = datetime.fromisoformat(line.split("=", 1)[1].strip().replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    return None
                return timestamp.astimezone(timezone.utc).isoformat()
    except (OSError, ValueError):
        return None
    return None


def _dispatch_worker_details(path: Path, summary: dict[str, Any]) -> dict[str, Any]:
    # Normalize supported summary formats without inventing timing.
    raw_workers = summary.get("workers")
    workers: dict[str, dict[str, Any]] = {}
    if isinstance(raw_workers, dict):
        for name, data in raw_workers.items():
            if name in NODES and name != "agt" and isinstance(data, dict):
                workers[name] = {"status": str(data.get("status") or "UNKNOWN")[:32]}

    attempts = summary.get("attempts")
    if not isinstance(attempts, list):
        attempts = []
    busy_count = sum(
        a.get("classification") == "WORKER_BUSY"
        for a in attempts if isinstance(a, dict)
    )
    selected = summary.get("selected_worker")
    if selected not in NODES or selected == "agt":
        selected = next(iter(workers)) if len(workers) == 1 else None

    duration = None
    worker_start = None
    if selected:
        workers.setdefault(selected, {"status": str(summary.get("status") or "UNKNOWN")[:32]})
        valid_attempts = [
            a for a in attempts
            if isinstance(a, dict) and a.get("worker") == selected
            and isinstance(a.get("duration_seconds"), (int, float))
            and a["duration_seconds"] >= 0
        ]
        chosen = next(
            (a for a in reversed(valid_attempts) if a.get("rc") == 0),
            valid_attempts[-1] if valid_attempts else None,
        )
        if chosen is not None:
            duration = chosen["duration_seconds"]
            attempt_number = chosen.get("attempt")
            if isinstance(attempt_number, int) and 0 < attempt_number <= 100:
                worker_start = _worker_start_from_log(path / f"{attempt_number}-{selected}.log")

        if isinstance(raw_workers, dict) and isinstance(raw_workers.get(selected), dict):
            data = raw_workers[selected]
            if isinstance(data.get("duration_seconds"), (int, float)) and data["duration_seconds"] >= 0:
                duration = data["duration_seconds"]
            if duration is not None and worker_start is None:
                # A single worker might have multiple PostgreSQL waves; the
                # first log is evidence of its start, never an inferred time.
                for log in sorted(path.glob(f"wave-*/{selected}.log"))[:12]:
                    worker_start = _worker_start_from_log(log)
                    if worker_start:
                        break

    total = summary.get("wall_seconds")
    overhead = (
        max(0, int(total - duration))
        if isinstance(total, (int, float)) and isinstance(duration, (int, float))
        and len(workers) == 1
        else None
    )
    return {
        "selected_worker": selected,
        "workers": workers,
        "busy_count": busy_count,
        "attempt_count": len(attempts),
        "worker_duration_seconds": duration,
        "worker_started_at": worker_start,
        "dispatch_overhead_seconds": overhead,
    }


def _recent_dispatches(
    limit: int = 35,
) -> list[dict[str, Any]]:
    if not LOG_ROOT.exists():
        return []
    paths = sorted(
        (
            p
            for p in LOG_ROOT.iterdir()
            if p.is_dir() and p.name.endswith("-distributed")
        ),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    result: list[dict[str, Any]] = []
    for path in paths[:limit]:
        bits = path.name.split("-")
        stamp = bits[0] if bits else ""
        fallback_sha_short = bits[1] if len(bits) > 1 else "unknown"
        fallback_suite = bits[-2] if len(bits) >= 2 else "unknown"
        summary_file = path / "summary.json"
        summary = None
        if summary_file.is_file():
            try:
                summary = json.loads(summary_file.read_text())
            except (OSError, json.JSONDecodeError):
                summary = None

        if isinstance(summary, dict):
            sha = summary.get("sha")
            sha_short = sha[:12] if isinstance(sha, str) else fallback_sha_short
            suite = str(summary.get("suite") or fallback_suite)
            repository = str(summary.get("repository") or "attention-router")
        else:
            sha = None
            sha_short = fallback_sha_short
            suite = fallback_suite
            repository = "attention-router"

        try:
            # These scheduler directory names are UTC, regardless of host TZ.
            started_at = datetime.strptime(
                stamp,
                "%Y%m%dT%H%M%S",
            ).replace(tzinfo=timezone.utc).isoformat()
        except ValueError:
            started_at = None
        age = int(time.time() - path.stat().st_mtime)
        finished_at = (
            datetime.fromtimestamp(summary_file.stat().st_mtime, timezone.utc).isoformat()
            if isinstance(summary, dict) else None
        )
        detail = _dispatch_worker_details(path, summary) if isinstance(summary, dict) else {}
        status = (
            summary.get("status")
            if isinstance(summary, dict)
            else "INCOMPLETE"  # a directory prefix cannot establish run identity
        )
        result.append({
            "id": path.name,
            "repository": repository,
            "sha_short": sha_short,
            "sha": sha,
            "suite": suite,
            "started_at": started_at,  # backward-compatible dispatch creation
            "dispatch_created_at": started_at,
            "finished_at": finished_at,  # summary receipt time, not a guessed worker timestamp
            "finished_at_source": "summary_mtime" if finished_at else None,
            "status": status,
            **detail,
            "wall_seconds": (
                summary.get("wall_seconds")
                if isinstance(summary, dict)
                else age
            ),
            "failure_class": (
                summary.get("failure_class")
                if isinstance(summary, dict)
                else None
            ),
            "total_passed_tests": (
                summary.get("total_passed_tests")
                if isinstance(summary, dict)
                else None
            ),
        })
    return result


def _dispatch(nodes: list[dict[str, Any]], recent: list[dict[str, Any]]) -> dict[str, Any] | None:
    active = [node for node in nodes if node.get("task")]
    if active:
        # Do not mix elapsed time or attributes between independent jobs. A
        # live task without exact provenance remains visible on its own card.
        tasks = [node["task"] for node in active]
        keys = {(task.get("repository"), task.get("sha"), task.get("suite")) for task in tasks}
        if len(keys) != 1:
            return None
        repository, sha, suite = next(iter(keys))
        if not repository or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha) or not suite:
            return None
        workers = [node["id"] for node in active if node["id"] != "agt"]
        # Without an observed control-plane dispatch, parallel matching
        # workers may be entirely independent runs of the same job.
        if len(workers) > 1 and not any(node["id"] == "agt" and node["task"].get("kind") == "DISPATCH" for node in active):
            return None
        # A live banner describes the observed job, not a certified dispatch receipt.
        return {
            "status": "RUNNING",
            "repository": repository,
            "sha": sha,
            "sha_short": sha[:12],
            "suite": suite,
            "selected_worker": workers[0] if len(workers) == 1 else None,
            "elapsed_seconds": max(task.get("elapsed_seconds", 0) for task in tasks),
            "source": "live-process",
        }
    if recent:
        latest = recent[0]
        return {
            "status": latest["status"],
            "repository": latest.get("repository", "attention-router"),
            "sha": latest.get("sha"),
            "sha_short": latest.get("sha_short"),
            "suite": latest.get("suite"),
            "elapsed_seconds": latest.get("wall_seconds"),
            "finished_at": latest.get("finished_at"),
            "selected_worker": latest.get("selected_worker"),
            "worker_duration_seconds": latest.get("worker_duration_seconds"),
            "dispatch_overhead_seconds": latest.get("dispatch_overhead_seconds"),
            "busy_count": latest.get("busy_count"),
            "source": "last-dispatch",
        }
    return None



def _safe_text(value: object, limit: int = 120) -> str:
    text_value = str(value or "").replace("\n", " ").replace("\r", " ").strip()
    text_value = re.sub(
        r"(?i)(token|secret|password|passwd|authorization|bearer|key)=([^\s&;]+)",
        r"\1=<redacted>",
        text_value,
    )
    text_value = re.sub(r"gh[ps]_[A-Za-z0-9_\-]{20,}", "<redacted-token>", text_value)
    return text_value[:limit] + ("…" if len(text_value) > limit else "")


def _tool_summary(tool_name: str, arguments: object) -> str:
    if not isinstance(arguments, dict):
        return "ação via plugin"
    if tool_name == "start_process":
        command = _safe_text(arguments.get("command"), 160)
        for label, pattern in (
            ("distributed CI", r"andy-ci-distributed\s+([0-9a-f]{12,40})\s+(\w+)"),
            ("CI reprofile", r"andy-ci-reprofile\s+([0-9a-f]{12,40})"),
            ("Codex", r"codex\s+exec"),
            ("Git", r"\bgit\s+(clone|fetch|push|commit|rebase|status)\b"),
            ("Docker", r"\bdocker\s+"),
            ("SSH", r"\bssh\s+"),
        ):
            match = re.search(pattern, command)
            if match:
                suffix = " · " + " · ".join(match.groups()) if match.groups() else ""
                return label + suffix
        return command or "console command"
    if tool_name in {"read_file", "write_file", "edit_block", "move_file", "list_directory"}:
        path = arguments.get("path") or arguments.get("source") or arguments.get("destination")
        return _safe_text(path, 110) if path else "filesystem"
    if tool_name in {"read_process_output", "interact_with_process", "kill_process", "force_terminate"}:
        pid = arguments.get("pid")
        return f"PID {pid}" if pid else "process session"
    if tool_name == "get_recent_tool_calls":
        return "histórico do plugin"
    return _safe_text(", ".join(str(key) for key in arguments.keys()), 100) or "plugin action"


def _tool_result_status(output: object) -> str:
    if isinstance(output, dict) and output.get("isError"):
        return "ERROR"
    return "DONE"


def _recent_tool_calls(limit: int = 24) -> list[dict[str, Any]]:
    if not TOOL_HISTORY.is_file():
        return []
    try:
        with TOOL_HISTORY.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            end = handle.tell()
            block = 65536
            data = b""
            position = end
            while position > 0 and data.count(b"\n") <= limit + 4:
                size = min(block, position)
                position -= size
                handle.seek(position)
                data = handle.read(size) + data
        lines = [line for line in data.splitlines() if line.strip()][-limit:]
    except OSError:
        return []

    calls: list[dict[str, Any]] = []
    for line in lines:
        try:
            record = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        tool_name = str(record.get("toolName") or "unknown")
        calls.append({
            "timestamp": record.get("timestamp"),
            "tool": tool_name,
            "summary": _tool_summary(tool_name, record.get("arguments")),
            "duration_ms": record.get("duration"),
            "status": _tool_result_status(record.get("output")),
        })
    return calls


def _desktop_commander_pid() -> int | None:
    try:
        result = subprocess.run(
            ["ps", "-eo", "pid=,args="],
            capture_output=True,
            text=True,
            timeout=0.5,
            check=True,
        )
        candidates = []
        for line in result.stdout.splitlines():
            match = re.match(r"\s*(\d+)\s+(.+)$", line)
            if not match:
                continue
            args = match.group(2)
            if "/opt/desktop-commander/node_modules/@wonderwhy-er/desktop-commander/dist/index.js" not in args:
                continue
            candidates.append((int(match.group(1)), args))
        for pid, args in candidates:
            if not args.rstrip().endswith(" remote"):
                return pid
        return candidates[0][0] if candidates else None
    except Exception:
        return None


def _active_console_sessions(root_pid: int | None) -> list[dict[str, Any]]:
    if root_pid is None:
        return []
    rows = process_rows()
    if rows is None:
        return []
    children: dict[int, list[int]] = {}
    for pid, (ppid, _, _) in rows.items():
        children.setdefault(ppid, []).append(pid)

    descendants: list[int] = []
    queue = list(children.get(root_pid, []))
    seen: set[int] = set()
    while queue:
        pid = queue.pop(0)
        if pid in seen:
            continue
        seen.add(pid)
        descendants.append(pid)
        queue.extend(children.get(pid, []))

    ignored_roots = {
        pid
        for pid in descendants
        if any(skip in rows[pid][2] for skip in ("screenshot_watch.sh", "andy-ops-panel"))
        or rows[pid][1] > 21600
    }

    def ignored_by_ancestor(pid: int) -> bool:
        current = pid
        visited: set[int] = set()
        while current in rows and current not in visited:
            if current in ignored_roots:
                return True
            visited.add(current)
            current = rows[current][0]
            if current == root_pid:
                return False
        return False

    sessions: list[dict[str, Any]] = []
    for pid in descendants:
        ppid, elapsed, args = rows[pid]
        if ignored_by_ancestor(pid):
            continue
        if args.startswith(("[", "/usr/bin/ssh-agent")):
            continue
        sessions.append({
            "pid": pid,
            "ppid": ppid,
            "elapsed_seconds": elapsed,
            "summary": _safe_text(args, 150),
        })
    sessions.sort(key=lambda item: item["elapsed_seconds"])
    return sessions[:8]


def _chat_status() -> dict[str, Any]:
    calls = _recent_tool_calls()
    pid = _desktop_commander_pid()
    sessions = _active_console_sessions(pid)
    last = calls[-1] if calls else None
    age_seconds = None
    # Tool history is a channel observation. A status/read or unrelated call
    # cannot be called terminal work just because it appeared recently.
    terminal_call = next((call for call in reversed(calls)
                          if call.get("tool") in ("start_process", "interact_with_process",
                                                  "read_process_output")), None)
    terminal_recent = False
    if terminal_call and terminal_call.get("timestamp"):
        try:
            terminal_at = datetime.fromisoformat(str(terminal_call["timestamp"]).replace("Z", "+00:00"))
            terminal_recent = 0 <= (datetime.now(timezone.utc)-terminal_at.astimezone(timezone.utc)).total_seconds() <= 10
        except ValueError:
            pass
    if last and last.get("timestamp"):
        try:
            stamp = datetime.fromisoformat(str(last["timestamp"]).replace("Z", "+00:00"))
            age_seconds = max(0, int((datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)).total_seconds()))
        except ValueError:
            pass

    if pid is None:
        channel_state = "OFFLINE"
    elif sessions:
        channel_state = "WORKING"
    elif age_seconds is not None and age_seconds <= 10:
        channel_state = "ACTIVE"
    else:
        channel_state = "IDLE"

    return {
        "plugin": "Remote Desktop Commander",
        "online": pid is not None,
        "pid": pid,
        "state": channel_state,
        "last_activity_age_seconds": age_seconds,
        "last_call": last,
        "active_sessions": sessions,
        # The bounded display may omit real activity; silence cannot prove a
        # remote agent is idle or thinking. These are not issue-level claims.
        "terminal_activity": "observed" if sessions or terminal_recent else "unknown",
        "agent_activity": "unknown",
        "recent_calls": list(reversed(calls)),
        "history_persistent": TOOL_HISTORY.is_file(),
    }


def _sample_loop() -> None:
    executor = ThreadPoolExecutor(max_workers=len(NODES) + 2)
    while True:
        cycle = time.monotonic()
        transport_future = executor.submit(sample_transport_observability)
        trace_future = executor.submit(sample_message_traces)
        futures = {
            executor.submit(_sample_node, node_id, cfg): node_id
            for node_id, cfg in NODES.items()
        }
        nodes_by_id: dict[str, dict[str, Any]] = {}
        for future in as_completed(futures):
            node_id = futures[future]
            try:
                nodes_by_id[node_id] = future.result()
            except Exception:
                cfg = NODES[node_id]
                nodes_by_id[node_id] = _unavailable_node(node_id, cfg, "OFFLINE")

        try:
            transport_observability = transport_future.result()
        except Exception as error:
            transport_observability = {
                "generated_at": datetime.now(timezone.utc).astimezone().isoformat(),
                "derived": {
                    "severity": "CRITICAL",
                    "divergence": True,
                    "divergences": [{
                        "code": "OBSERVABILITY_PROBE_FAILED",
                        "severity": "CRITICAL",
                        "detail": type(error).__name__,
                    }],
                    "recovery_gate": {
                        "state": "UNKNOWN",
                        "reason": "probe failed",
                    },
                },
                "timeline": [],
            }

        try:
            message_traces = trace_future.result()
        except Exception as error:
            message_traces = {
                "generated_at": datetime.now(timezone.utc).astimezone().isoformat(),
                "ok": False,
                "error": type(error).__name__,
                "traces": [],
            }

        nodes = _reconcile_node_identities([nodes_by_id[node_id] for node_id in NODES])
        history = _recent_dispatches()
        for node in nodes:
            if node["id"] == "agt":
                continue
            node["last_job"] = next(
                (
                    {
                        "sha_short": job["sha_short"],
                        "suite": job["suite"],
                        "status": job["workers"][node["id"]]["status"],
                        "finished_at": job.get("finished_at"),
                        "worker_started_at": job.get("worker_started_at"),
                        "worker_duration_seconds": job.get("worker_duration_seconds"),
                        "busy_count": job.get("busy_count", 0),
                    }
                    for job in history
                    if node["id"] in job.get("workers", {})
                ),
                None,
            )
        recent = history[:7]
        payload = {
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(),
            "nodes": nodes,
            "dispatch": _dispatch(nodes, recent),
            "recent": recent,
            "chat": _chat_status(),
            "transport_observability": transport_observability,
            "message_traces": message_traces,
            "investigator_activity": sample_investigator_activity(),
        }
        with _state_lock:
            _state.clear()
            _state.update(payload)

        remaining = POLL_SECONDS - (time.monotonic() - cycle)
        if remaining > 0:
            time.sleep(remaining)


class OpsHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PROJECT_DIR), **kwargs)

    def log_message(self, _format: str, *_args: Any) -> None:
        return

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        frame_src = (
            "frame-src 'self' " + " ".join(FRAME_SOURCES)
            if FRAME_SOURCES
            else "frame-src 'none'"
        )
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
            f"{frame_src}; frame-ancestors 'none'",
        )
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, payload: dict[str, Any], status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            self._json({"status": "ok", "service": "andy-ops-panel"})
            return
        if path == "/api/status":
            with _state_lock:
                payload = json.loads(json.dumps(_state))
            self._json(payload)
            return
        if path == "/api/orchestrator/state":
            self._json(read_snapshot(PROJECT_DIR))
            return
        if path == "/api/tcpbrain/status":
            self._json(sample_tcpbrain())
            return
        if path == "/api/ar1001":
            self._json(cached_sample())
            return
        if path in ("/api/context-performance/runs", "/api/context-performance/view"):
            route = path.rsplit("/", 1)[-1]
            payload, status = context_performance(route, urlsplit(self.path).query)
            self._json(payload, status)
            return
        if path == "/api/config":
            self._json({"observability": {
                **OBSERVABILITY_CONFIG, "context_tempo_url": _observability_url("ANDY_OPS_CONTEXT_TEMPO_URL"),
            }})
            return
        super().do_GET()


def main() -> None:
    threading.Thread(target=_sample_loop, name="ops-sampler", daemon=True).start()
    time.sleep(0.35)
    server = ThreadingHTTPServer((LISTEN_ADDRESS, LISTEN_PORT), OpsHandler)
    print(f"Andy Ops Panel listening on http://{LISTEN_ADDRESS}:{LISTEN_PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
