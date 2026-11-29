"""Drive one authorized Andy intervention using the unchanged promotion gates.

Check is the default. Execution requires the sealed manifest and the owner's
explicit permission to publish the phase records. Each phase derives fresh
evidence; a refusal preserves the hold and stops, without retrying uncertainty.
"""

import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops/context-canary"
C = runpy.run_path(str(OPS / "existing_intervention.py"))
P = runpy.run_path(str(OPS / "existing_operation_records.py"))
R = C["RUNTIME"]


def command(args):
    result = subprocess.run([str(x) for x in args], capture_output=True, cwd=ROOT, timeout=2400)
    R["require"](result.returncode == 0, "INTERVENTION_STEP_REFUSED")
    return json.loads(result.stdout)


def execute(directory, *, mode, authorization, publish, worker, runner=command):
    R["require"](mode in {"apply", "rollback"} and publish is True, "EXPLICIT_OPERATION_REQUIRED")
    manifest, _ = C["load"](directory)
    manifest_hash = R["digest"](directory / "manifest.json")
    contract = R["read"](C["sealed"](manifest["publication"]))
    P["validate_authorization"](R["read"](authorization), plan_sha256=manifest_hash,
                                operations=contract["operations"], now=datetime.now(UTC))
    prefix = [sys.executable]
    phases = C["APPLY"] if mode == "apply" else C["ROLLBACK"]
    for _ in range(len(phases) + 1):
        result = runner([*prefix, OPS / "existing_intervention.py", mode, directory,
                         "--authorize-manifest", manifest_hash])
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
    except Exception:
        raise SystemExit("EXISTING_INTERVENTION_WINDOW_REFUSED") from None
