"""Materialize existing V2 records inside one explicitly authorized intervention.

The coordinator supplies a sealed plan and derives each private approval_ref
from actual phase evidence. This helper does not authorize a phase, migrate,
merge or deploy. Dry run is the default. Publishing additionally requires the
owner's explicit, bounded authorization to create these GitHub records; it is
not inferred from a request to prepare an intervention.
"""

import argparse
import ast
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import subprocess
import time


ROOT = Path(__file__).resolve().parents[2]
CONFIRM = "AUTHORIZE_OWNER_V2_RECORD_PUBLICATION_FOR_THIS_INTERVENTION"


def require(value, reason):
    if not value:
        raise ValueError("EXISTING_RECORDS_" + reason)


def body(record):
    return "```json\n" + json.dumps(record, sort_keys=True, indent=2) + "\n```"


def source_digest(root):
    tree = ast.parse((root / "ops/context-canary/release_schema.py").read_text())
    node = next(node for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "FILES" for target in node.targets))
    result = sha256()
    for name in ast.literal_eval(node.value):
        result.update(name.encode())
        result.update(sha256((root / name).read_bytes()).digest())
    return result.hexdigest()


def post(body_text):
    """Structured stdin only: no token, body, approval or shell interpolation."""
    response = subprocess.run([
        "gh", "api", "--hostname", "github.com", "--method", "POST",
        "repos/escossio/attention-router/issues/428/comments", "--input", "-",
    ], input=json.dumps({"body": body_text}), text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=45, check=False)
    require(response.returncode == 0, "PUBLICATION_UNCONFIRMED")
    return json.loads(response.stdout)


def validate_authorization(authorization, *, plan_sha256, operations, now):
    require(set(authorization) == {"version", "owner", "plan_sha256", "confirmation",
        "authorized_at", "expires_at", "operations"}, "AUTHORIZATION_FIELDS")
    require(type(authorization["version"]) is int and authorization["version"] == 1
            and authorization["owner"] == "escossio" and authorization["confirmation"] == CONFIRM
            and authorization["plan_sha256"] == plan_sha256
            and re.fullmatch(r"[0-9a-f]{64}", plan_sha256)
            and authorization["operations"] == operations, "OWNER_AUTHORIZATION_REQUIRED")
    issued, expires = (datetime.fromisoformat(authorization[name]) for name in ("authorized_at", "expires_at"))
    require(issued.utcoffset() == expires.utcoffset() == timedelta(0)
            and issued <= now < expires and expires - issued <= timedelta(hours=24), "OWNER_WINDOW_REQUIRED")
    return expires


def evidence(*, root, plan, phase, gate, fetch, now, archive):
    """Use the original verifier's identity/policy/check/OCI mechanisms."""
    operation = phase["operation"]
    require(operation in plan["operations"] and operation in gate["OPERATIONS"], "OPERATION_NOT_AUTHORIZED")
    require(re.fullmatch(r"[0-9a-f]{64}", phase["approval_ref"]), "PRIVATE_REF_REQUIRED")
    number = plan["pr"]
    require(type(number) is int and number > 0, "PR_REQUIRED")
    pr = fetch(f"pulls/{number}")
    integrated = pr.get("merge_commit_sha")
    require(pr.get("merged") is True and re.fullmatch(r"[0-9a-f]{40}", integrated or "")
            and pr["head"]["sha"] == plan["head"]
            and pr["base"]["repo"]["full_name"] == gate["REPO"] and pr["base"]["ref"] == "main",
            "AUTHORIZED_HEAD_NOT_INTEGRATED")
    require(re.search(r"(?:^|[\s(\[<*`])(?:#|escossio/attention-router#|https://github\.com/escossio/attention-router/issues/)428(?![\w/-])",
                      pr.get("body") or ""), "GATE_REFERENCE_REQUIRED")
    gate["single_owner_identity"](fetch, pr)
    decisions = {}
    for review in sorted(fetch(f"pulls/{number}/reviews?per_page=100", key=""),
                         key=lambda x: (x["submitted_at"] or "", x["id"])):
        if review["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            decisions[review["user"]["login"]] = review["state"]
    require("CHANGES_REQUESTED" not in decisions.values(), "OUTSTANDING_REVIEW_OBJECTION")
    commit = fetch(f"git/commits/{integrated}")
    require(commit["sha"] == integrated and commit["tree"]["sha"] == plan["tree"]
            and len(commit.get("parents", [])) == 2 and commit["parents"][1]["sha"] == plan["head"],
            "AUTHORIZED_TREE_CHANGED")
    ancestry = fetch(f"compare/{integrated}...main?per_page=1")
    require(ancestry["merge_base_commit"]["sha"] == integrated
            and ancestry["status"] in {"ahead", "identical"}, "MAIN_ANCESTRY_CHANGED")
    protection = fetch("branches/main/protection/required_status_checks")
    rules = fetch("rules/branches/main?per_page=100", key="")
    expected = gate["required_check_apps"](protection["checks"], rules)
    gate["single_owner_policy"](protection, rules, expected, fetch("branches/main/protection"))
    checks = {name: gate["check_identities"](sha, fetch(
        f"commits/{sha}/check-runs?filter=all&per_page=100", key="check_runs"), expected, now)
        for name, sha in (("head", plan["head"]), ("integrated", integrated))}
    ids = [item["check_run_id"] for value in checks.values() for item in value.values()]
    require(len(ids) == len(set(ids)), "CHECK_ID_REUSED")
    gate["verify_checkout"](root, integrated, plan["tree"])
    artifact = phase["artifact"]
    gate_name = gate["OPERATIONS"][operation]
    if gate_name in {"G3", "G4"}:
        require(artifact == source_digest(root), "RUNNER_CHANGED")
        artifact_digest = artifact
    else:
        require(re.fullmatch(r"ghcr\.io/escossio/attention-router@sha256:[0-9a-f]{64}", artifact), "OCI_REQUIRED")
        artifact_digest = artifact.rsplit(":", 1)[1]
        gate["verify_private_oci"](root, archive, integrated, artifact_digest, runtime_profile="existing-api")
    return {"version": 2, "record_type": "technical_acceptance", "mode": "single_owner",
            "decision": "accepted", "assurance": gate["SINGLE_OWNER_ASSURANCE"],
            "gate": gate_name, "operation": operation, "pr": number, "sha": integrated,
            "head": plan["head"], "tree": plan["tree"], "artifact_sha256": artifact_digest,
            "checks": checks}


def materialize(*, root, plan, plan_sha256, authorization, phase, archive=None,
                publish=False, journal, preflight, fetch=None, publish_comment=post,
                clock=lambda: datetime.now(UTC), wait=time.sleep):
    """Called by the fixed coordinator after deriving and validating phase facts.

    journal(event) must durably persist before/after each POST and refuse replay;
    preflight() must rederive phase from the sealed plan, real evidence and state.
    A crash/timeout remains UNCONFIRMED; never guess a comment ID or auto-retry.
    """
    gate = runpy.run_path(str(root / "ops/context-canary/verify_github_promotion.py"))
    fetch = fetch or gate["github"]
    require(callable(journal) and callable(preflight), "COORDINATOR_REQUIRED")
    require(preflight() == phase, "PHASE_EVIDENCE_CHANGED")
    now = clock()
    deadline = validate_authorization(authorization, plan_sha256=plan_sha256,
                                      operations=plan["operations"], now=now)
    accepted = evidence(root=root, plan=plan, phase=phase, gate=gate, fetch=fetch, now=now, archive=archive)
    # Leave headroom for separate server timestamps and full verification.
    require(deadline - now > timedelta(minutes=2), "WINDOW_TOO_SHORT")
    accepted["expires_at"] = min(deadline, now + timedelta(minutes=25)).isoformat()
    if not publish:
        return {"status": "DRY_RUN_NO_PUBLICATION", "operation": phase["operation"],
                "technical_record_sha256": sha256(body(accepted).encode()).hexdigest()}
    require(preflight() == phase, "PHASE_EVIDENCE_CHANGED")
    validate_authorization(authorization, plan_sha256=plan_sha256, operations=plan["operations"], now=clock())
    journal({"state": "TECHNICAL_POST_STARTED", "operation": phase["operation"]})
    technical = publish_comment(body(accepted))
    require(type(technical.get("id")) is int and technical["id"] > 0
            and gate["record_body"](technical) == accepted and technical["body"] == body(accepted), "TECHNICAL_POST_UNCONFIRMED")
    journal({"state": "TECHNICAL_POSTED", "operation": phase["operation"], "comment_id": technical["id"]})
    created = gate["utc_time"](technical["created_at"])
    # GitHub timestamps have second precision; V2 requires strict ordering.
    delay = (created + timedelta(seconds=2) - clock()).total_seconds()
    require(delay <= 5, "SERVER_CLOCK_DIVERGED")
    if delay > 0:
        wait(delay)
    require(preflight() == phase, "PHASE_EVIDENCE_CHANGED")
    validate_authorization(authorization, plan_sha256=plan_sha256, operations=plan["operations"], now=clock())
    operation_record = {key: accepted[key] for key in (
        "version", "mode", "gate", "operation", "pr", "sha", "artifact_sha256", "expires_at")}
    operation_record.update(record_type="operation_authorization", approval_ref=phase["approval_ref"],
                            technical_acceptance_id=technical["id"],
                            technical_acceptance_sha256=sha256(technical["body"].encode()).hexdigest())
    journal({"state": "OPERATION_POST_STARTED", "operation": phase["operation"]})
    operation = publish_comment(body(operation_record))
    require(type(operation.get("id")) is int and operation["id"] > 0
            and gate["record_body"](operation) == operation_record, "OPERATION_POST_UNCONFIRMED")
    journal({"state": "OPERATION_POSTED", "operation": phase["operation"], "comment_id": operation["id"]})
    # The unmodified verifier reads both REAL records back from GitHub.
    gate["verify"](operation["id"], phase["operation"], root, phase["artifact"], archive=archive,
                   approval_ref=phase["approval_ref"], fetch=fetch, runtime_profile="existing-api")
    journal({"state": "VERIFIED", "operation": phase["operation"], "comment_id": operation["id"]})
    return {"status": "VERIFIED", "comment_id": operation["id"], "technical_comment_id": technical["id"]}


def offline_database_preflight(directory, authorization_path, archive, runtime_directory):
    """Reject an unmerged or unauthorized offline attempt before DB closure."""
    offline = runpy.run_path(str(ROOT / "ops/context-canary/offline_v2_preflight.py"))
    helpers = offline["HELPERS"]
    directory = helpers["sealed"](directory, directory=True)
    plan_raw = helpers["private_bytes"](directory / "offline-plan.json")
    offline_plan = json.loads(plan_raw, object_pairs_hook=helpers["unique_pairs"])
    offline["validate_plan"](offline_plan)
    plan_sha256 = sha256(plan_raw).hexdigest()
    require(offline_plan["version"] == 2, "OFFLINE_BOUND_PLAN_REQUIRED")
    authorization = json.loads(helpers["private_bytes"](authorization_path),
                               object_pairs_hook=helpers["unique_pairs"])
    operations = list(offline["PHASES"])
    validate_authorization(authorization, plan_sha256=plan_sha256,
                           operations=operations, now=datetime.now(UTC))
    gate = offline["load_gate"](ROOT)
    gate["verify_checkout"](ROOT, offline_plan["sha"], offline_plan["tree"])
    require(offline["runner_digest"](ROOT) == offline_plan["runner_sha256"]
            and offline["archive_digest"](archive) == offline_plan["oci_archive_sha256"],
            "OFFLINE_ARTIFACT_CHANGED")
    offline["verify_bound_inputs"](directory, runtime_directory, offline_plan)
    pr = gate["github"](f"pulls/{offline_plan['pr']}")
    require(pr.get("merged") is True and pr.get("merge_commit_sha") == offline_plan["sha"]
            and pr.get("head", {}).get("sha") is not None,
            "OFFLINE_MAIN_INTEGRATION_REQUIRED")
    publication_plan = {"pr": offline_plan["pr"], "head": pr["head"]["sha"],
                        "tree": offline_plan["tree"], "operations": operations}
    return offline_plan, plan_sha256, authorization, publication_plan, gate


def offline_database_phase(*, directory, runtime_directory, authorization_path, archive,
                           operation, context, approval_ref, journal, preflight, publish=False):
    """Bridge a closed CI03 phase to the unchanged V2 publisher.

    Publication is an explicit call with a separate, bounded owner record.
    This function does not infer permission from the offline plan, a fixture,
    a dry run, or an already published comment ID.
    """
    offline_plan, plan_sha256, authorization, publication_plan, gate = (
        offline_database_preflight(directory, authorization_path, archive, runtime_directory))
    offline = runpy.run_path(str(ROOT / "ops/context-canary/offline_v2_preflight.py"))
    require(operation in offline["PHASES"]
            and context["attempt_id"] == offline_plan["attempt_id"]
            and offline["database_phase_reference"](
                offline_plan, plan_sha256, operation, context) == approval_ref,
            "OFFLINE_PHASE_BINDING_INVALID")
    artifact = (offline_plan["runner_sha256"] if operation != "authority_apply" else
                gate["IMAGE"] + "@sha256:" + offline_plan["oci_manifest_sha256"])
    phase = {"operation": operation, "approval_ref": approval_ref, "artifact": artifact}
    require(preflight() == phase, "OFFLINE_LIVE_PHASE_CHANGED")
    return materialize(root=ROOT, plan=publication_plan, plan_sha256=plan_sha256,
        authorization=authorization, phase=phase, archive=Path(archive),
        publish=publish, journal=journal, preflight=preflight)


def run(directory, authorization_path, operation, *, publish=False):
    coordinator = runpy.run_path(str(ROOT / "ops/context-canary/existing_intervention.py"))
    runtime = coordinator["RUNTIME"]
    with runtime["locked"](directory):
        manifest, _ = coordinator["load"](directory)
        contract = runtime["read"](coordinator["sealed"](manifest["publication"]))
        require(set(contract) == {"version", "pr", "head", "tree", "operations"}
                and contract["version"] == 1 and isinstance(contract["operations"], list)
                and len(contract["operations"]) == len(set(contract["operations"]))
                and all(re.fullmatch(r"[0-9a-f]{40}", contract[name]) for name in ("head", "tree")),
                "CONTRACT_INVALID")
        manifest_hash = runtime["digest"](directory / "manifest.json")
        authorization = runtime["read"](authorization_path)
        package = runtime["read"](Path(manifest["runtime"]["directory"]) / "package.json")
        state_path = directory / "publication-state.json"
        state = runtime["read"](state_path) if state_path.exists() else {
            "manifest_sha256": manifest_hash, "operations": {}}
        require(state["manifest_sha256"] == manifest_hash and operation not in state["operations"],
                "REPLAY_OR_UNCONFIRMED_PUBLICATION")

        def preflight():
            return coordinator["publication_phase"](directory, operation)

        def journal(event):
            state["operations"].setdefault(operation, []).append(event)
            runtime["write"](state_path, state)

        result = materialize(root=ROOT, plan=contract, plan_sha256=manifest_hash,
            authorization=authorization, phase=preflight(), archive=Path(package["archive"]),
            publish=publish, journal=journal, preflight=preflight)
        if publish:
            coordinator["record_publication"](directory, operation, result["comment_id"])
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path, help="Sealed manifest.json")
    parser.add_argument("--authorization", required=True, type=Path)
    parser.add_argument("--phase", required=True)
    parser.add_argument("--publish", action="store_true", help="Requires explicit owner publication authorization")
    args = parser.parse_args()
    try:
        require(args.plan.name == "manifest.json", "MANIFEST_PATH_INVALID")
        print(json.dumps(run(args.plan.parent, args.authorization, args.phase, publish=args.publish), sort_keys=True))
    except BaseException:
        raise SystemExit("EXISTING_OPERATION_RECORDS_REFUSED") from None
