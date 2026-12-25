"""Transient systemd/cgroup boundary for the blocked native candidate.

Only the trusted controller can start a private attempt. The worker has a
finite external lifetime and never receives controller credentials.
"""
import json
import os
import re
import subprocess
import stat
import sys
import tempfile
import time
import uuid
from pathlib import Path

NAME = re.compile(r"andy-(?:doc|eng)-[0-9a-f]{32}")
HEX = re.compile(r"[0-9a-f]{32}")
CGROOT = Path("/sys/fs/cgroup")
BOOT = Path("/proc/sys/kernel/random/boot_id")
LEASE_SECONDS = 6
STOP_SECONDS = 2


class ContainmentError(RuntimeError):
    pass


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(data, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
        tmp = f.name
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load(path):
    if path.is_symlink() or path.stat().st_uid != 0 or path.stat().st_mode & 0o077:
        raise ContainmentError("unsafe_identity_file")
    return json.loads(path.read_text())


def private_attempt(root):
    root = Path(root)
    if (os.geteuid() != 0 or root.resolve() != root or not NAME.fullmatch(root.name)
            or root.stat().st_uid != 0 or root.stat().st_mode & 0o077):
        raise ContainmentError("invalid_attempt_directory")
    return root


def unit_for(root):
    return root.name + ".service"


def description(root):
    return ("Andy engineering fixture " if root.name.startswith("andy-eng-")
            else "Andy documentary ") + root.name


def engineering_limits(job):
    """Validate resource limits before creating an engineering cgroup."""
    if not isinstance(job, dict) or job.get("mode") not in ("engineering_fixture", "native_engineering", "engineering_account_probe"):
        raise ContainmentError("engineering_fixture_job_invalid")
    required = ({"mode","cpu","memory_bytes","pids"} if job["mode"] == "engineering_fixture"
                else {"mode","cpu","memory_bytes","pids","dedicated","context","engineering"}
                if job["mode"] == "native_engineering"
                else {"mode","cpu","memory_bytes","pids","dedicated","context"})
    if set(job) != required:
        raise ContainmentError("engineering_fixture_job_invalid")
    if (type(job["cpu"]) is not int or not 1 <= job["cpu"] <= 1
            or type(job["memory_bytes"]) is not int or not 16*1024**2 <= job["memory_bytes"] <= 2*1024**3
            or type(job["pids"]) is not int or not 4 <= job["pids"] <= 96):
        raise ContainmentError("engineering_fixture_limits")
    return {"cpu":job["cpu"],"memory_bytes":job["memory_bytes"],"pids":job["pids"]}


def verify_effective_limits(root, limits):
    cg = CGROOT / cg_for(root).lstrip("/")
    cpu = (cg / "cpu.max").read_text().split()
    if (len(cpu) != 2 or not all(x.isdecimal() for x in cpu)
            or int(cpu[1]) <= 0 or int(cpu[0]) != limits["cpu"] * int(cpu[1])
            or (cg / "memory.max").read_text().strip() != str(limits["memory_bytes"])
            or (cg / "pids.max").read_text().strip() != str(limits["pids"])):
        raise ContainmentError("engineering_effective_limits_mismatch")


def cg_for(root):
    return "/system.slice/" + unit_for(root)


def command(args, timeout=2):
    return subprocess.run(args, text=True, capture_output=True, timeout=timeout,
                          env={"PATH": "/usr/bin:/bin", "LANG": "C"})


def show(root):
    fields = ("Id", "LoadState", "ActiveState", "InvocationID", "ControlGroup",
              "Description", "MainPID", "KillMode", "SendSIGKILL", "Restart", "Delegate",
              "RuntimeMaxUSec", "TimeoutStopUSec")
    res = command(["/usr/bin/systemctl", "show", unit_for(root),
                   *["--property=" + field for field in fields]])
    values = dict(line.split("=", 1) for line in res.stdout.splitlines() if "=" in line)
    if values.get("LoadState") == "not-found":
        return None
    if res.returncode or not set(fields) <= set(values):
        raise ContainmentError("systemd_inspection_failed")
    return values


def kernel_identity(cgroup):
    p = CGROOT / cgroup.lstrip("/")
    try:
        fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        st = os.fstat(fd)
        return [st.st_dev, st.st_ino]
    finally:
        os.close(fd)


def intent_for(root):
    record = load(root / "unit-intent.json")
    if (record.get("unit") != unit_for(root) or record.get("cgroup") != cg_for(root)
            or record.get("boot") != BOOT.read_text().strip()
            or record.get("attempt") != root.name
            or type(record.get("deadline")) not in (int, float)):
        raise ContainmentError("intent_identity_mismatch")
    return record


def verify_bound(root, bound, info):
    rec = intent_for(root)
    if (bound.get("intent") != rec or not HEX.fullmatch(bound.get("invocation", ""))
            or not isinstance(bound.get("kernel"), list) or len(bound["kernel"]) != 2
            or info is None or info["Id"] != rec["unit"]
            or info["InvocationID"] != bound["invocation"]
            or info["ControlGroup"] != rec["cgroup"]
            or info["Description"] != description(root)
            or info["KillMode"] != "control-group" or info["SendSIGKILL"] != "yes"
            or info["Restart"] != "no" or info["Delegate"] != "no"
            or info["RuntimeMaxUSec"] != rec["runtime_property"]
            or info["TimeoutStopUSec"] != "2s"
            or kernel_identity(rec["cgroup"]) != bound["kernel"]):
        raise ContainmentError("bound_identity_mismatch")



def observe_binding(root, bound, info):
    """Reuse already verified systemd identity; never use display names alone."""
    try:
        from linux_processes import process_identity
        verify_bound(root, bound, info)
        if root.name.startswith("andy-eng-"):
            verify_effective_limits(root, engineering_limits(load(root / "unit-job.json")))
        identity = process_identity(int(info["MainPID"]))
        if identity["boot"] != bound["intent"]["boot"]:
            return None
        # Recheck process and cgroup membership around the read.
        if Path(f"/proc/{identity['pid']}/cgroup").read_text().strip() != "0::"+bound["intent"]["cgroup"]:
            return None
        if process_identity(identity["pid"]) != identity:
            return None
        return dict(identity, unit=bound["intent"]["unit"],
                    invocation=bound["invocation"], kernel=bound["kernel"])
    except (ContainmentError, OSError, ValueError, KeyError, ImportError):
        return None


def progress_from_log(root):
    """Bounded read of the existing private Codex JSONL; no payload export.
    A buffered/partial stream is not evidence of inactivity or internal thought.
    """
    try:
        fd = os.open(root / "smoke.stdout", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(f.fileno())
            elapsed = time.time() - info.st_mtime
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                    or not 0 <= info.st_size <= 262144 or not 0 <= elapsed <= 30):
                return None
            data = f.read(262145)
        if len(data) > 262144:
            return None
        lines = data.split(b"\n")
        phase, count, ids = "unknown", 0, set()
        for line in lines[:-1]:  # never accept a partial event
            row = json.loads(line)
            kind = row.get("type")
            if kind == "thread.started" and phase == "unknown" and str(uuid.UUID(row["thread_id"])) == row["thread_id"]:
                phase = "thread_open"
            elif kind == "turn.started" and phase == "thread_open":
                phase = "turn_open"
            elif kind == "item.completed" and phase == "turn_open" and isinstance(row.get("item"),dict) and row["item"].get("type") in ("reasoning","agent_message"):
                identifier = row["item"].get("id")
                if not isinstance(identifier,str) or not re.fullmatch(r"item_[0-9]+",identifier) or identifier in ids:
                    return None
                ids.add(identifier)  # completed item is progress, never current reasoning
            elif kind == "item.completed" and phase == "thread_open":
                from controller import CODE_MODE_WARNING
                if row.get("item") != {"id":"item_0","type":"error","message":CODE_MODE_WARNING} or "item_0" in ids:
                    return None
                ids.add("item_0")
            elif kind == "turn.completed" and phase == "turn_open":
                phase = "turn_closed"
            else:
                return None
            count += 1
        if count:
            return {"source":"codex_event","phase":phase,"count":count,
                    "at":max(0,time.monotonic()-elapsed)}
    except (OSError, ValueError, TypeError, AttributeError, KeyError, ImportError):
        pass
    return None


def notify_observation(guard, binding, presence, heartbeat=False, progress=None):
    callback = getattr(guard, "observe_execution", None)
    if callback is not None:
        callback(binding, presence, heartbeat, progress)


def inspect_observation(root, binding):
    """No signals, no recovery writes; a missing/reused unit is not success."""
    try:
        root = private_attempt(root)
        bound = load(root / "unit-bound.json")
        rec = intent_for(root)
        info = show(root)
        if info is None and kernel_identity(rec["cgroup"]) is None:
            if (bound["intent"] == rec and binding["boot"] == rec["boot"]
                    and binding["unit"] == rec["unit"] and binding["invocation"] == bound["invocation"]
                    and binding["kernel"] == bound["kernel"]):
                return binding, "absent"
        current = observe_binding(root, bound, info)
        return current, "present" if current else "unknown"
    except (ContainmentError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return None, "unknown"


def start(root, seconds, job, guard=None):
    root = private_attempt(root)
    if type(seconds) is not int or not 6 <= seconds <= 120:
        raise ContainmentError("invalid_containment_window")
    if (root / "unit-intent.json").exists() or show(root) is not None or kernel_identity(cg_for(root)):
        raise ContainmentError("attempt_reuse")
    is_engineering = root.name.startswith("andy-eng-")
    if is_engineering:
        limits = engineering_limits(job)
        resource_properties = ["--property=CPUQuota="+str(limits["cpu"]*100)+"%",
                               "--property=MemoryMax="+str(limits["memory_bytes"]),
                               "--property=TasksMax="+str(limits["pids"]),
                               # PrivateTmp hides attempt roots under /var/tmp
                               # before ReadWritePaths is applied on this host.
                               "--property=PrivateTmp=no",
                               "--property=ProtectSystem=strict","--property=ProtectHome=yes",
                               "--property=ReadWritePaths="+str(root),
                               "--property=NoNewPrivileges=yes"]
        if job["mode"] == "engineering_fixture":
            resource_properties.append("--property=PrivateNetwork=yes")
        # Native engineering creates and verifies its own allowlisted network
        # namespace before any Codex RPC. The trusted setup needs host DNS.
    else:
        if job.get("mode") == "engineering_fixture":
            raise ContainmentError("engineering_fixture_wrong_namespace")
        resource_properties = ["--property=MemoryMax=5G","--property=TasksMax=256"]
    runtime = seconds - STOP_SECONDS
    # systemctl renders whole minutes using min notation, so preserve the exact
    # expected representation independently of the configured number of seconds.
    mins, secs = divmod(runtime, 60)
    runtime_property = " ".join(x for x in (f"{mins}min" if mins else "",
                                            f"{secs}s" if secs else "") if x)
    record = {"attempt": root.name, "unit": unit_for(root), "cgroup": cg_for(root),
              "boot": BOOT.read_text().strip(), "deadline": time.monotonic()+seconds,
              "runtime_property": runtime_property}
    atomic(root / "unit-job.json", job)
    atomic(root / "unit-intent.json", record)  # durable before the start side effect
    log = root / "unit-private.log"
    log.touch(mode=0o600, exist_ok=False)
    result = command(["/usr/bin/systemd-run", "--quiet", "--no-block", "--collect",
                      "--unit="+record["unit"], "--description="+description(root),
                      "--property=Type=exec", "--property=ExitType=main",
                      "--property=RuntimeMaxSec="+str(runtime),
                      "--property=TimeoutStartSec=2s", "--property=TimeoutStopSec=2s",
                      "--property=KillMode=control-group", "--property=SendSIGKILL=yes",
                      "--property=Restart=no", "--property=Delegate=no",
                      *resource_properties,
                      "--property=LimitCORE=0", "--property=StandardOutput=append:"+str(log),
                      "--property=StandardError=append:"+str(log),
                      "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LANG=C",
                      "/usr/bin/python3", "-B", str(Path(__file__).resolve()), "worker", str(root)])
    if result.returncode:
        raise ContainmentError("transient_start_uncertain")
    # The unit's worker will not create namespace helpers until both the bound
    # invocation and a fresh controller lease have been durably published.
    until = min(record["deadline"]-STOP_SECONDS, time.monotonic()+5)
    while time.monotonic() < until:
        info = show(root)
        identity = kernel_identity(record["cgroup"])
        if info and identity and HEX.fullmatch(info["InvocationID"]) and int(info["MainPID"]) > 0:
            bound = {"intent": record, "invocation": info["InvocationID"], "kernel": identity}
            verify_bound(root, bound, info)
            atomic(root / "unit-bound.json", bound)
            if is_engineering:
                verify_effective_limits(root, limits)
            if guard is not None:
                identity = observe_binding(root, bound, info)
                notify_observation(guard, identity, "present" if identity else "unknown")
            return bound
        time.sleep(.05)
    raise ContainmentError("transient_identity_not_bound")


def renew(root, bound, guard=None, *, max_seconds=LEASE_SECONDS):
    info = show(root)
    verify_bound(root, bound, info)
    if root.name.startswith("andy-eng-"):
        verify_effective_limits(root, engineering_limits(load(root / "unit-job.json")))
    if type(max_seconds) not in (int,float) or not 0 < max_seconds <= LEASE_SECONDS:
        raise ContainmentError("invalid_lease_interval")
    expiry = min(bound["intent"]["deadline"]-STOP_SECONDS, time.monotonic()+max_seconds)
    if expiry <= time.monotonic():
        raise ContainmentError("lease_expired")
    atomic(root / "unit-lease.json", {"invocation": bound["invocation"], "expires": expiry})
    if guard is not None:
        identity = observe_binding(root, bound, info)
        notify_observation(guard, identity, "present" if identity else "unknown", heartbeat=identity is not None,
                           progress=progress_from_log(root) if identity else None)


def clean(root):
    """Proof of absence, not just absence of a remembered PID."""
    record = intent_for(root)
    return show(root) is None and kernel_identity(record["cgroup"]) is None


def reconcile(root, *, wait=4):
    """Stop only the exact persisted cgroup; unknown/reused identity blocks."""
    root = private_attempt(root)
    rec = intent_for(root)
    if clean(root):
        # An unbound attempted start may still be queued; wait for its deadline.
        if not (root / "unit-bound.json").exists() and time.monotonic() < rec["deadline"]:
            raise ContainmentError("unbound_start_not_yet_expired")
        atomic(root / "unit-clean.json", {"attempt": root.name, "boot": rec["boot"], "clean": True})
        return
    if not (root / "unit-bound.json").exists():
        raise ContainmentError("unbound_identity_no_signal")
    bound = load(root / "unit-bound.json")
    info = show(root)
    if info is None and clean(root):
        atomic(root / "unit-clean.json", {"attempt": root.name, "boot": rec["boot"], "clean": True})
        return
    verify_bound(root, bound, info)
    fd = os.open(CGROOT / rec["cgroup"].lstrip("/"), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if [st.st_dev, st.st_ino] != bound["kernel"]:
            raise ContainmentError("kernel_identity_changed")
        killfd = os.open("cgroup.kill", os.O_WRONLY | os.O_NOFOLLOW, dir_fd=fd)
        try:
            os.write(killfd, b"1")
        finally:
            os.close(killfd)
    finally:
        os.close(fd)
    until = time.monotonic()+wait
    while time.monotonic() < until:
        if clean(root):
            atomic(root / "unit-clean.json", {"attempt": root.name, "boot": rec["boot"], "clean": True})
            return
        time.sleep(.05)
    raise ContainmentError("cgroup_cleanup_unconfirmed")


def lease_check(root, bound):
    rec = intent_for(root)
    lease = load(root / "unit-lease.json")
    own = Path("/proc/self/cgroup").read_text().strip()
    if (own != "0::"+rec["cgroup"] or kernel_identity(rec["cgroup"]) != bound["kernel"]
            or lease.get("invocation") != bound["invocation"]
            or time.monotonic() >= min(lease["expires"], rec["deadline"]-STOP_SECONDS)):
        raise ContainmentError("controller_lease_missing_or_expired")


def run_unit(root, dedicated, context, seconds, guard, *, account_probe=False):
    root = private_attempt(root)
    guard()
    result = None
    try:
        job = {"mode": "native_account_probe" if account_probe else "native",
               "dedicated": str(dedicated), "context": context}
        observer = hasattr(guard, "observe_execution")
        bound = start(root, seconds, job, guard) if observer else start(root, seconds, job)
        while time.monotonic() < bound["intent"]["deadline"]-STOP_SECONDS:
            if clean(root):
                break
            guard()
            if clean(root):
                break
            try:
                if observer:
                    renew(root, bound, guard)
                else:
                    renew(root, bound)
            except ContainmentError:
                if clean(root):
                    break
                raise
            time.sleep(.5)
        if not clean(root):
            raise ContainmentError("native_unit_window_or_cleanup")
        result = load(root / "unit-result.json")
    finally:
        if (root / "unit-intent.json").exists():
            reconcile(root)
    guard()
    if not isinstance(result, dict) or result.get("cleanup_confirmed") is not True:
        raise ContainmentError("native_result_missing")
    return result


def worker(root):
    root = private_attempt(root)
    rec = intent_for(root)
    until = min(rec["deadline"]-STOP_SECONDS, time.monotonic()+5)
    while not (root / "unit-bound.json").exists() or not (root / "unit-lease.json").exists():
        if time.monotonic() >= until:
            raise ContainmentError("controller_did_not_release")
        time.sleep(.05)
    bound = load(root / "unit-bound.json")
    lease_check(root, bound)
    job = load(root / "unit-job.json")
    if root.name.startswith("andy-eng-") and job.get("mode") not in ("engineering_fixture", "native_engineering", "engineering_account_probe"):
        raise ContainmentError("engineering_fixture_job_invalid")
    if job["mode"] == "native":
        from native_harness import run_candidate
        remaining = int(rec["deadline"]-STOP_SECONDS-time.monotonic())
        result = run_candidate(root, job["dedicated"], job["context"], remaining,
                               lambda: lease_check(root, bound))
    elif job["mode"] == "native_account_probe" and root.name.startswith("andy-doc-"):
        from native_harness import run_candidate
        remaining = int(rec["deadline"]-STOP_SECONDS-time.monotonic())
        result = run_candidate(root, job["dedicated"], job["context"], remaining,
                               lambda: lease_check(root, bound), metadata_only=True)
    elif job["mode"] == "native_engineering" and root.name.startswith("andy-eng-"):
        from native_harness import run_candidate
        engineering_limits(job)
        remaining = int(rec["deadline"]-STOP_SECONDS-time.monotonic())
        result = run_candidate(root, job["dedicated"], job["context"], remaining,
                               lambda: lease_check(root, bound), engineering=job["engineering"])
    elif job["mode"] == "engineering_account_probe" and root.name.startswith("andy-eng-"):
        from native_harness import run_candidate
        engineering_limits(job)
        remaining = int(rec["deadline"]-STOP_SECONDS-time.monotonic())
        result = run_candidate(root, job["dedicated"], job["context"], remaining,
                               lambda: lease_check(root, bound), metadata_only=True)
    elif job["mode"] == "engineering_fixture" and root.name.startswith("andy-eng-"):
        # No agent, auth, provider, user commands or checkout access.
        # Independent process checks lease even if controller disappears.
        engineering_limits(job)
        atomic(root / "fixture-ready.json", {"attempt":root.name,"fixture_only":True})
        while True:
            lease_check(root, bound)
            time.sleep(.05)
    elif job["mode"] == "synthetic":
        # Fixed test payload, no provider and no service outside this unit.
        import signal
        resistant = "import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(300)"
        child = subprocess.Popen([sys.executable, "-c",
            "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c',sys.argv[1]]);time.sleep(300)", resistant])
        time.sleep(.2)
        atomic(root / "fixture-ready.json", {"supervisor": os.getpid(), "child": child.pid,
                                             "phase": job.get("phase")})
        if job.get("phase") == "cleanup":
            child.terminate()
            child.wait(timeout=2)
            atomic(root / "fixture-cleanup.json", {"cooperative_reaped": True})
        if job.get("phase") == "timeout":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            time.sleep(300)
        while True:
            lease_check(root, bound)
            time.sleep(.05)
    else:
        raise ContainmentError("invalid_worker_mode")
    atomic(root / "unit-result.json", result)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "worker":
        raise SystemExit(2)
    worker(Path(sys.argv[2]))
