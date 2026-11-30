"""Drive one authorized Andy intervention using the unchanged promotion gates.

Check is the default. Execution requires the sealed manifest and the owner's
explicit permission to publish the phase records. Each phase derives fresh
evidence; a refusal preserves the hold and stops, without retrying uncertainty.
"""

import argparse
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops/context-canary"
C = runpy.run_path(str(OPS / "existing_intervention.py"))
P = runpy.run_path(str(OPS / "existing_operation_records.py"))
R = C["RUNTIME"]
F = C["FAILURES"]


class WindowChildRefused(ValueError):
    def __init__(self, returncode=None):
        super().__init__("EXISTING_RUNTIME_INTERVENTION_STEP_REFUSED")
        self.returncode = returncode


class WindowFailurePersistenceRefused(RuntimeError):
    pass


def command(args):
    try:
        result = subprocess.run([str(x) for x in args], capture_output=True, cwd=ROOT, timeout=2400)
    except (subprocess.TimeoutExpired, OSError):
        raise WindowChildRefused() from None
    if result.returncode != 0:
        raise WindowChildRefused(result.returncode)
    return json.loads(result.stdout)


def persist_failure(directory, record):
    """Atomic, durable, private and write-once; never replace a prior failure."""
    directory = R["private"](directory, directory=True)
    path = directory / "window-failure.json"
    fd, temporary = tempfile.mkstemp(prefix=".window-failure-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(R["canonical"](record) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path, follow_symlinks=False)
        os.unlink(temporary)
        directory_fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return {"path": str(path), "sha256": R["digest"](R["private"](path))}


def capture_intervention_failure(directory, manifest, manifest_hash, mode, attempt_id, error):
    """Same narrow boundary used by the real window and disposable CI proof.

    The nonce belongs to this invocation. An old failed journal or a child
    stream cannot authorize replay, carry arbitrary text, or claim success.
    """
    R["require"](mode in {"apply", "rollback"} and isinstance(attempt_id, str)
                 and len(attempt_id) == 32 and all(char in "0123456789abcdef" for char in attempt_id)
                 and isinstance(manifest_hash, str) and C["HEX"].fullmatch(manifest_hash), "FAILURE_SCOPE_INVALID")
    record = {"version": 1, "status": "REFUSED", "manifest_sha256": manifest_hash,
              "mode": mode, "attempt_id": attempt_id, "observed_at": datetime.now(UTC).isoformat(),
              "diagnostic_status": "DIAGNOSTIC_UNAVAILABLE", "failure_code": "ORIGIN_RECEIPT_UNAVAILABLE"}
    if isinstance(error, WindowChildRefused) and type(error.returncode) is int and -255 <= error.returncode <= 255:
        record["child_returncode"] = error.returncode
        if error.returncode == F["PERSISTENCE_EXIT"]:
            record["failure_code"] = "INTERVENTION_PERSISTENCE_REFUSED"
            record["persistence_code"] = "INTERVENTION_PERSISTENCE_REFUSED"
    try:
        state = R["read"](directory / "state.json")
        R["require"](set(state) == {"version", "manifest_sha256", "apply", "rollback", "binding"}
                     and state["version"] == 1 and state["manifest_sha256"] == manifest_hash,
                     "FAILURE_JOURNAL_MISMATCH")
        R["require"](mode == "apply" and isinstance(state[mode], list) and len(state[mode]) == 1,
                     "FAILURE_PHASE_SCOPE_REFUSED")
        row = state[mode][-1]
        R["require"](row["status"] == "UNCERTAIN" and row["phase"] == "maintenance_apply"
                     and row.get("attempt_id") == attempt_id, "FAILURE_ATTEMPT_MISMATCH")
        C["validate_journal"]({**state, mode: state[mode][:-1]}, manifest_hash)
        approval = C["phase_input"](directory, row["phase"], manifest_hash)
        R["require"](approval is not None and R["digest"](directory / "approvals" / (row["phase"] + ".json"))
                     == row["input_sha256"], "FAILURE_APPROVAL_CHANGED")
        if "local_failure_code" in row or "local_failure_substep" in row:
            local_code = row.get("local_failure_code")
            R["require"](local_code in C["LOCAL_FAILURES"]
                         and row.get("local_failure_substep") == C["LOCAL_FAILURES"][local_code],
                         "LOCAL_FAILURE_CODE_INVALID")
            record.update(local_failure_code=local_code,
                          local_failure_substep=C["LOCAL_FAILURES"][local_code])
        if "persistence_code" in row:
            R["require"](row["persistence_code"] == "ORIGIN_PERSISTENCE_REFUSED"
                         and row.get("child_returncode") == F["PERSISTENCE_EXIT"], "PERSISTENCE_CODE_INVALID")
            record["origin_persistence_code"] = row["persistence_code"]
        if row.get("failure_status") == "DIAGNOSTIC_UNAVAILABLE":
            allowed = {"CONTEXT_PERSISTENCE_REFUSED", "ORIGIN_RECEIPT_UNAVAILABLE",
                       "ORIGIN_PERSISTENCE_REFUSED", "ORIGIN_RECEIPT_VERIFICATION_REFUSED"}
            R["require"](row.get("failure_code") in allowed, "FAILURE_CODE_INVALID")
            record["failure_code"] = row["failure_code"]
        else:
            R["require"](row.get("failure_status") in {"ORIGIN_RECEIPT_VERIFIED", "ORIGIN_VERIFIED_PERSISTENCE_REFUSED"},
                         "FAILURE_RECEIPT_NOT_VERIFIED")
            maintenance = Path(manifest["maintenance"]["directory"])
            R["require"](R["digest"](R["private"](maintenance / "package.json"))
                         == manifest["maintenance"]["sha256"], "FAILURE_PACKAGE_CHANGED")
            receipt = F["verify_reference"](row["failure_ref"], expected_directory=maintenance,
                expected_phase=row["phase"], expected_manifest_sha256=manifest_hash,
                expected_package_sha256=manifest["maintenance"]["sha256"],
                expected_comment_id=approval["comment_id"], expected_attempt_id=attempt_id)
            R["require"](row.get("failure_code") == receipt["guard_code"]
                         and row.get("failure_substep") == receipt["substep"], "FAILURE_JOURNAL_REASON_CHANGED")
            record.update(diagnostic_status=row["failure_status"], failure_ref=row["failure_ref"],
                          failure_code=receipt["guard_code"], failure_substep=receipt["substep"])
    except FileNotFoundError:
        pass
    except Exception:
        record["failure_code"] = "ORIGIN_RECEIPT_VERIFICATION_REFUSED"
    try:
        return persist_failure(directory, record)
    except BaseException:
        raise WindowFailurePersistenceRefused("EXISTING_WINDOW_FAILURE_PERSISTENCE_REFUSED") from None


def execute(directory, *, mode, authorization, publish, worker, runner=command):
    R["require"](mode in {"apply", "rollback"} and publish is True, "EXPLICIT_OPERATION_REQUIRED")
    manifest, _ = C["load"](directory)
    manifest_hash = R["digest"](directory / "manifest.json")
    contract = R["read"](C["sealed"](manifest["publication"]))
    P["validate_authorization"](R["read"](authorization), plan_sha256=manifest_hash,
                                operations=contract["operations"], now=datetime.now(UTC))
    R["require"](not (directory / "window-failure.json").exists(), "PRIOR_WINDOW_FAILURE_REQUIRES_RECONCILIATION")
    prefix = [sys.executable]
    phases = C["APPLY"] if mode == "apply" else C["ROLLBACK"]
    for _ in range(len(phases) + 1):
        attempt_id = uuid4().hex
        try:
            result = runner([*prefix, OPS / "existing_intervention.py", mode, directory,
                             "--authorize-manifest", manifest_hash, "--failure-attempt-id", attempt_id])
        except BaseException as error:
            capture_intervention_failure(directory, manifest, manifest_hash, mode, attempt_id, error)
            raise
        if result.get("status") == ("APPLIED" if mode == "apply" else "ROLLED_BACK"):
            return result
        R["require"](result.get("status") == "AWAITING_EXISTING_PHASE_APPROVAL"
                     and result.get("phase") in phases, "PHASE_RESULT_UNCONFIRMED")
        phase = result["phase"]
        P["validate_authorization"](R["read"](authorization), plan_sha256=manifest_hash,
                                    operations=contract["operations"], now=datetime.now(UTC))
        runner([*prefix, OPS / "prepare_existing_phase.py", directory, phase,
                "--authorize-manifest", manifest_hash, "--worker", worker])
        runner([*prefix, OPS / "existing_operation_records.py", "--plan", directory / "manifest.json",
                "--authorization", authorization, "--phase", phase, "--publish"])
    raise ValueError("EXISTING_INTERVENTION_INCOMPLETE")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--mode", choices=("check", "apply", "rollback"), default="check")
    parser.add_argument("--authorization", type=Path)
    parser.add_argument("--publish-owner-records", action="store_true")
    parser.add_argument("--worker", choices=("ci01", "ci02", "ci03"), default="ci03")
    args = parser.parse_args()
    try:
        result = C["plan"](args.directory) if args.mode == "check" else execute(
            args.directory, mode=args.mode, authorization=args.authorization,
            publish=args.publish_owner_records, worker=args.worker)
        print(json.dumps(result, sort_keys=True))
    except WindowFailurePersistenceRefused:
        print("EXISTING_WINDOW_FAILURE_PERSISTENCE_REFUSED", file=sys.stderr)
        raise SystemExit(F["PERSISTENCE_EXIT"]) from None
    except Exception:
        raise SystemExit("EXISTING_INTERVENTION_WINDOW_REFUSED") from None
