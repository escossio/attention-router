"""Read-only offline plan binding; GitHub and attestation fixtures are synthetic."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import runpy

import pytest

from test_github_promotion import (  # noqa: F401
    HEAD, NOW, SHA, TREE, gate, release, single_owner_release, verify,
)

ROOT = Path(__file__).resolve().parents[1]
MODULE = runpy.run_path(str(ROOT / "ops/context-canary/offline_v2_preflight.py"))
preflight = MODULE["verify_plan"]
PHASES = MODULE["PHASES"]


def private_json(path, value):
    path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")
    path.chmod(0o600)


@pytest.fixture
def plan_fixture(tmp_path, monkeypatch, single_owner_release):  # noqa: F811
    _, old_record, api, git, commands, acceptance, _ = single_owner_release
    tmp_path.chmod(0o700)
    evidence = tmp_path / "evidence.json"
    private_json(evidence, {"scope": "SYNTHETIC_EVIDENCE"})
    archive = tmp_path / "fixture.oci.tar"
    archive.write_bytes(b"synthetic OCI fixture, not a real attestation")
    archive.chmod(0o600)
    source = MODULE["runner_digest"](ROOT)
    plan = {
        "version": 1, "profile": MODULE["PROFILE"], "attempt_id": "1" * 32,
        "sha": SHA, "tree": TREE, "pr": 5, "database_sha256": "2" * 64,
        "evidence_sha256": sha256(evidence.read_bytes()).hexdigest(),
        "runner_sha256": source, "oci_manifest_sha256": "3" * 64,
        "oci_image_id": "4" * 64, "oci_archive_sha256": sha256(archive.read_bytes()).hexdigest(),
    }
    plan_path = tmp_path / "offline-plan.json"
    private_json(plan_path, plan)
    plan_hash = sha256(plan_path.read_bytes()).hexdigest()
    ids = {}
    for index, phase in enumerate(PHASES):
        technical_id, operation_id = 20 + 2 * index, 21 + 2 * index
        ids[phase] = operation_id
        artifact = plan["oci_manifest_sha256"] if phase == "authority_apply" else source
        accepted = deepcopy(acceptance)
        accepted.update(operation=phase, gate=gate["OPERATIONS"][phase], artifact_sha256=artifact)
        technical = deepcopy(api["issues/comments/6"])
        technical.update(id=technical_id, body="\x60\x60\x60json\n" + json.dumps(accepted) + "\n\x60\x60\x60")
        api[f"issues/comments/{technical_id}"] = technical
        record = deepcopy(old_record)
        record.update(operation=phase, gate=accepted["gate"], artifact_sha256=artifact,
                      approval_ref=MODULE["approval_reference"](plan_hash, phase),
                      technical_acceptance_id=technical_id,
                      technical_acceptance_sha256=sha256(technical["body"].encode()).hexdigest())
        operation = deepcopy(api["issues/comments/7"])
        operation.update(id=operation_id, body="\x60\x60\x60json\n" + json.dumps(record) + "\n\x60\x60\x60")
        api[f"issues/comments/{operation_id}"] = operation

    def fetch(endpoint, **kwargs):
        return deepcopy(api[endpoint])

    calls = []
    def real_verifier(*args, **kwargs):
        calls.append(args[1])
        return verify(*args, **kwargs, fetch=fetch, now=NOW)

    adapter_gate = dict(gate, verify=real_verifier, github=fetch)
    monkeypatch.setitem(preflight.__globals__, "ROOT", tmp_path)
    monkeypatch.setitem(preflight.__globals__, "runner_digest", lambda root: source)
    monkeypatch.setitem(preflight.__globals__, "utc_now", lambda: NOW)
    monkeypatch.setitem(preflight.__globals__, "load_gate", lambda root: adapter_gate)
    # Only the OCI transport/attestation endpoint is simulated here; the real
    # canonical verifier still checks the V2 records, identities and exact SHA.
    monkeypatch.setitem(verify.__globals__, "verify_private_oci",
                        lambda *a, **k: "sha256:" + plan["oci_image_id"])

    def run():
        return preflight(tmp_path, root=tmp_path, archive=archive, comment_ids=ids)

    return run, plan, ids, api, git, calls, evidence, archive, plan_path, adapter_gate


def test_real_verifier_contract_composed(plan_fixture):
    run, plan, ids, _, _, calls, _, _, plan_path, _ = plan_fixture
    result = run()
    assert calls == list(PHASES)
    assert result["status"] == "VERIFIED_PREFLIGHT_ONLY"
    assert result["approval_origin"] == "GITHUB_V2"
    assert result["production_authorization"] is False
    assert result["custody_verified"] is False
    assert result["plan_sha256"] == sha256(plan_path.read_bytes()).hexdigest()
    assert result["attempt_id"] == plan["attempt_id"]
    for phase, value in result["approvals"].items():
        assert value["comment_id"] == ids[phase]
        assert value["record"]["record_type"] == "operation_authorization"


@pytest.mark.parametrize("field", ["evidence", "archive", "dirty_checkout", "reused_comment"])
def test_input_drift_refused_before_verification(plan_fixture, field):
    run, _, ids, _, git, calls, evidence, archive, _, _ = plan_fixture
    if field == "evidence":
        evidence.write_bytes(evidence.read_bytes() + b" ")
    elif field == "archive":
        archive.write_bytes(archive.read_bytes() + b" ")
    elif field == "dirty_checkout":
        git[("status", "--porcelain=v1", "--untracked-files=all", "--ignored=matching",
             "--ignore-submodules=none")] = "?? changed.py"
    else:
        ids["roles_apply"] = ids["schema_apply"]
    with pytest.raises((ValueError, RuntimeError)):
        run()
    assert calls == []


def test_plan_attempt_binding_cannot_reuse_records(plan_fixture):
    run, plan, _, _, _, calls, _, _, plan_path, _ = plan_fixture
    private_json(plan_path, dict(plan, attempt_id="f" * 32))
    with pytest.raises(ValueError, match="autorização privada diverge"):
        run()
    assert calls == ["schema_apply"]


def test_v2_technical_body_change_refused(plan_fixture):
    run, _, ids, api, _, _, _, _, _, _ = plan_fixture
    record = json.loads(api[f"issues/comments/{ids['roles_apply']}"]["body"].split("\n")[1])
    technical = api[f"issues/comments/{record['technical_acceptance_id']}"]
    technical["body"] += " "
    with pytest.raises(ValueError, match="digest do aceite"):
        run()


def test_final_record_recheck_detects_edit(plan_fixture):
    run, _, ids, _, _, calls, _, _, _, adapter_gate = plan_fixture
    original = adapter_gate["github"]
    def changed(endpoint, **kwargs):
        result = original(endpoint, **kwargs)
        if endpoint == f"issues/comments/{ids['schema_apply']}":
            result["updated_at"] = "2026-01-01T11:59:00Z"
        return result
    adapter_gate["github"] = changed
    with pytest.raises(ValueError, match="editado"):
        run()
    assert calls == list(PHASES)


def test_source_digest_covers_offline_runner():
    import ast
    tree = ast.parse((ROOT / "ops/context-canary/release_schema.py").read_text())
    files = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "FILES" for t in n.targets))
    assert {"ops/context-canary/offline_window.py", "ops/context-canary/execute_offline_database.py",
            "ops/context-canary/offline_v2_preflight.py"} <= set(files)
    assert len(MODULE["runner_digest"](ROOT)) == 64


@pytest.fixture
def bound_plan_fixture(plan_fixture):
    _, plan, ids, api, _, _, evidence, archive, plan_path, _ = plan_fixture
    directory = plan_path.parent
    runtime = directory / "runtime"
    runtime.mkdir(mode=0o700)
    owner = {"tenant_id": "tenant-fixture", "owner_id": "owner-fixture",
             "binding_id": "binding-fixture", "account": "account-fixture",
             "start": "2026-01-01T00:00:00+00:00"}
    scope = {"scope": owner, "indexer_roles": [], "authority_id": "authority-fixture",
             "environment": "test"}
    for name, value in (("catalog.json", {}), ("acl.json", {}), ("scope.json", scope)):
        private_json(directory / name, value)
    env = {
        "COGNITIVE_RUNTIME_CANARY_TENANT_ID": owner["tenant_id"],
        "PERSISTENT_MEMORY_CANARY_BINDING_ID": owner["binding_id"],
        "STAGED_CONTEXT_CANARY_OWNER_ID": owner["owner_id"],
        "STAGED_CONTEXT_CANARY_SOURCE_ACCOUNT": owner["account"],
        "OWNER_DIRECT_TEXT_START_AT": owner["start"],
        "CONTEXT_EPOCH_AUTHORITY_ID": scope["authority_id"],
        "CONTEXT_EPOCH_ENVIRONMENT": scope["environment"],
        "OWNER_DIRECT_TEXT_INGRESS_PROFILE": "existing_api",
        "DATABASE_URL": "postgresql+psycopg://ar_test:synthetic@127.0.0.1/attention_router_test",
    }
    runtime_helpers = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
    flags = runtime_helpers["FLAGS"]
    authority = runpy.run_path(str(ROOT / "ops/context-canary/existing_context_authority.py"))
    secret_dir = directory / "fixture-secrets"
    secret_dir.mkdir(mode=0o700)
    epoch_dir = directory / "fixture-epoch"
    epoch_dir.mkdir(mode=0o700)
    secrets = {}
    volumes = [{"type": "bind", "source": str(epoch_dir), "target": "/run/context-epoch", "read_only": False}]
    roles = authority["role_names"](owner)
    values = dict(zip(("context_reader_dsn", "context_consent_writer_dsn"),
                      [f"postgresql+psycopg://{role}:{'x' * 40}@127.0.0.1/attention_router_test" for role in roles],
                      strict=True))
    values["context_epoch_key"] = "k" * 40
    for name, value in values.items():
        path = secret_dir / name
        path.write_text(value)
        path.chmod(0o600)
        secrets[str(path)] = sha256(path.read_bytes()).hexdigest()
        volumes.append({"type": "bind", "source": str(path), "target": "/run/secrets/" + name,
                        "read_only": True})
    for name, active in (("off.json", False), ("on.json", True)):
        private_json(runtime / name, {"services": {"api": {"environment": {
            **env, **dict.fromkeys(flags, str(active).lower())}, "volumes": volumes}}})
    private_json(runtime / "before.json", {})
    private_json(runtime / "rollback-evidence.json", {})
    for name in ("rollback-evidence.log", "gateway-before.conf", "gateway-on.conf"):
        path = runtime / name
        path.write_text("synthetic fixture")
        path.chmod(0o600)
    package = {"version": 1, "directory": str(runtime), "maintenance": None,
               "identity": {"service": "api"}, "sha": plan["sha"],
               "artifact": "ghcr.io/escossio/attention-router@sha256:" + plan["oci_manifest_sha256"],
               "candidate_image": "sha256:" + plan["oci_image_id"],
               "archive_sha256": plan["oci_archive_sha256"], "archive": str(archive),
               "base_files": {}, "secrets": secrets,
               "gateway": {"source": str(runtime / "gateway-before.conf"),
                           "baseline_sha256": sha256((runtime / "gateway-before.conf").read_bytes()).hexdigest(),
                           "candidate_sha256": sha256((runtime / "gateway-on.conf").read_bytes()).hexdigest()},
               "files": {p.name: sha256(p.read_bytes()).hexdigest() for p in runtime.iterdir()}}
    private_json(runtime / "package.json", package)
    private_json(runtime / "state.json", {"state": "PREPARED", "attempts": [],
                 "package_sha256": sha256((runtime / "package.json").read_bytes()).hexdigest()})
    prepared = MODULE["prepared_inputs"](directory, runtime)
    assert prepared["status"] == "PREPARED_INPUTS_ONLY"
    assert prepared["production_authorization"] is False
    assert prepared["custody_verified"] is False
    assert not (directory / "custody.json").exists()
    from datetime import UTC, datetime
    backup_helpers = runpy.run_path(str(ROOT / "ops/context-canary/offline_backup_evidence.py"))
    database = {"system_id": "123", "database": "fixture", "oid": 42}
    snapshot = {"database": database, "backend": {"pid": 123, "started_at": NOW.isoformat()},
                "revision": "0067_vector_lock_order", "admission_open": True,
                "snapshot": "100:100:", "claims": dict.fromkeys(backup_helpers["CLAIMS"], 0),
                "sequence_sha256": "b" * 64, "sequence_count": 1,
                "counts_sql": "SELECT 'fixture'", "counts": '{"fixture": 1}'}
    private_json(directory / "custody.json", {"version": 1, "snapshot": snapshot,
                 "stopped": {"scope": "SYNTHETIC_ONLY", "stopped_sha256": "a" * 64}})
    private_json(directory / "stop-spec.json", {"fixture_only": True})
    for name in ("backup.dump", "roles.sql"):
        path = directory / name
        path.write_text("synthetic fixture")
        path.chmod(0o600)
    hashes = {"backup_sha256": sha256((directory / "backup.dump").read_bytes()).hexdigest(),
              "roles_sha256": sha256((directory / "roles.sql").read_bytes()).hexdigest()}
    private_json(directory / "expected.json", {**hashes, "database": database["database"],
                 "revision": snapshot["revision"], "counts_sql": snapshot["counts_sql"],
                 "counts": snapshot["counts"]})
    private_json(directory / "restore-receipt.json", {**hashes, "status": "RESTORE_VERIFIED",
                 "revision": snapshot["revision"], "verified_at_utc": datetime.now(UTC).isoformat()})
    facts, _ = backup_helpers["verify_artifacts"](directory, helpers=MODULE["HELPERS"])
    private_json(evidence, facts)
    plan.update(version=2, inputs_sha256=prepared["inputs_sha256"],
                database_sha256=sha256(MODULE["HELPERS"]["canonical"](database)).hexdigest(),
                evidence_sha256=sha256(evidence.read_bytes()).hexdigest())
    private_json(plan_path, plan)
    for phase, comment_id in ids.items():
        comment = api[f"issues/comments/{comment_id}"]
        record = json.loads(comment["body"].split("\n")[1])
        record["approval_ref"] = MODULE["approval_reference"](sha256(plan_path.read_bytes()).hexdigest(), phase)
        comment["body"] = "\x60\x60\x60json\n" + json.dumps(record) + "\n\x60\x60\x60"

    def run():
        return preflight(directory, root=directory, archive=archive, comment_ids=ids,
                         runtime_directory=runtime)
    return run, directory, runtime, plan, package, plan_path


def test_bound_plan_composes_real_verifier_without_claiming_custody(bound_plan_fixture):
    run, directory, _, plan, _, _ = bound_plan_fixture
    result = run()
    pins = {name: sha256((directory / name).read_bytes()).hexdigest()
            for name in ("catalog.json", "acl.json", "scope.json")}
    assert result["database_inputs_sha256"] == sha256(MODULE["HELPERS"]["canonical"](pins)).hexdigest()
    assert result["inputs_sha256"] == plan["inputs_sha256"]
    assert result["status"] == "VERIFIED_PREFLIGHT_ONLY"
    assert result["production_authorization"] is False
    assert result["custody_verified"] is False


@pytest.mark.parametrize("name", ["catalog.json", "acl.json", "scope.json", "backup.dump",
                                  "roles.sql", "custody.json", "restore-receipt.json"])
def test_bound_plan_rejects_input_drift(bound_plan_fixture, name):
    run, directory, _, _, _, _ = bound_plan_fixture
    path = directory / name
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises((ValueError, RuntimeError)):
        run()


def test_bound_plan_rejects_wrong_database(bound_plan_fixture):
    _, directory, runtime, plan, _, _ = bound_plan_fixture
    with pytest.raises(RuntimeError, match="DATABASE_BINDING_MISMATCH"):
        MODULE["verify_bound_inputs"](directory, runtime, dict(plan, database_sha256="f" * 64))


@pytest.mark.parametrize("field", ["owner", "flag", "other_config"])
def test_preparation_refuses_runtime_scope_or_configuration_drift(bound_plan_fixture, field):
    _, directory, runtime, _, package, _ = bound_plan_fixture
    path = runtime / "off.json"
    config = json.loads(path.read_text())
    env = config["services"]["api"]["environment"]
    if field == "owner":
        env["STAGED_CONTEXT_CANARY_OWNER_ID"] = "another-owner"
    elif field == "flag":
        env["OWNER_DIRECT_TEXT_QUERY_ENABLED"] = "true"
    else:
        config["services"]["api"]["command"] = ["different"]
    private_json(path, config)
    package["files"]["off.json"] = sha256(path.read_bytes()).hexdigest()
    private_json(runtime / "package.json", package)
    private_json(runtime / "state.json", {"state": "PREPARED", "attempts": [],
                 "package_sha256": sha256((runtime / "package.json").read_bytes()).hexdigest()})
    with pytest.raises((ValueError, RuntimeError), match="RUNTIME_"):
        MODULE["prepared_inputs"](directory, runtime)


def test_bound_plan_requires_post_stop_files_and_does_not_accept_boolean(bound_plan_fixture):
    _, directory, runtime, plan, _, _ = bound_plan_fixture
    evidence = directory / "evidence.json"
    value = json.loads(evidence.read_text())
    value["no_write_gap"] = True
    private_json(evidence, value)
    with pytest.raises(RuntimeError, match="BOUND_EVIDENCE_REQUIRED"):
        MODULE["verify_bound_inputs"](directory, runtime, plan)


@pytest.mark.parametrize("operation", ["runtime_apply", "canary_enable", "canary_disable",
                                       "authority_disable", "runtime_rollback"])
def test_separate_runtime_v2_record_verification(plan_fixture, operation):
    _, plan, ids, api, _, calls, _, archive, plan_path, adapter_gate = plan_fixture
    old_id = ids["authority_apply"]
    original = deepcopy(api[f"issues/comments/{old_id}"])
    record = json.loads(original["body"].split("\n")[1])
    technical = deepcopy(api[f"issues/comments/{record['technical_acceptance_id']}"])
    accepted = json.loads(technical["body"].split("\n")[1])
    accepted.update(operation=operation, gate=gate["OPERATIONS"][operation])
    technical.update(id=80, body="\x60\x60\x60json\n" + json.dumps(accepted) + "\n\x60\x60\x60")
    ref = sha256(("synthetic phase binding " + operation).encode()).hexdigest()
    record.update(operation=operation, gate=accepted["gate"], approval_ref=ref,
                  technical_acceptance_id=80,
                  technical_acceptance_sha256=sha256(technical["body"].encode()).hexdigest())
    original.update(id=81, body="\x60\x60\x60json\n" + json.dumps(record) + "\n\x60\x60\x60")
    api["issues/comments/80"] = technical
    api["issues/comments/81"] = original
    verified = MODULE["verify_operation_record"](adapter_gate, plan, operation, 81,
        root=plan_path.parent, archive=archive, approval_ref=ref)
    MODULE["recheck_operation_record"](adapter_gate, plan, operation, 81, verified)
    assert calls == [operation]
    assert verified["operation"] == operation
    assert verified["oci_image_id"] == "sha256:" + plan["oci_image_id"]
    with pytest.raises(ValueError, match="autorização privada diverge"):
        MODULE["verify_operation_record"](adapter_gate, plan, operation, 81,
            root=plan_path.parent, archive=archive, approval_ref="f" * 64)


def test_fixture_runtime_handoff_checks_package_without_runtime_mutation(bound_plan_fixture, monkeypatch):
    from test_offline_database_executor import Window, callbacks

    _, directory, runtime, _, _, _ = bound_plan_fixture
    executor = MODULE["HELPERS"]
    monkeypatch.setitem(executor["WINDOW"], "OfflineWindow", Window)
    evidence = directory / "evidence.json"
    private_json(evidence, {"version": 1, "custody_sha256": "a" * 64,
                            "backup_sha256": "b" * 64, "restore_sha256": "c" * 64,
                            "no_write_gap": True})
    pins = {directory / name: executor["digest"](directory / name)
            for name in ("catalog.json", "acl.json", "scope.json")}
    pin = sha256(executor["canonical"]({p.name: d for p, d in pins.items()})).hexdigest()
    phases, approvals, _ = callbacks(evidence)
    extras = {"schema_apply": {"revision": "0072_context_index_fence"},
              "roles_apply": {"legacy_acl_preserved": True},
              "authority_apply": {"authority_receipt_sha256": "a" * 64}}
    for name in phases:
        def phase(connection, held, *, operation=name):
            held()
            return {"status": "COMMITTED", "operation": operation, "inputs_sha256": pin,
                    **extras[operation]}
        phases[name] = phase
    with executor["attempt_lock"](directory) as lock:
        result = executor["_execute"](directory, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True, verify_lock=lock,
            canonical_inputs=pins)
    helper = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
    state_before = (runtime / "state.json").read_bytes()
    review = helper["review_offline_fixture_handoff"](runtime, database_directory=directory,
                                                     journal_sha256=result["journal_sha256"])
    assert review["status"] == "OFFLINE_FIXTURE_PACKAGE_REVIEW_ONLY"
    assert review["runtime_authorized"] is False
    assert review["production_authorization"] is False
    assert (runtime / "state.json").read_bytes() == state_before
    assert not (runtime / "authority-state.json").exists()
    (runtime / "on.json").write_bytes(b"{}")
    with pytest.raises((RuntimeError, ValueError), match="FILE_CHANGED"):
        helper["review_offline_fixture_handoff"](runtime, database_directory=directory,
                                                journal_sha256=result["journal_sha256"])


def test_fixture_runtime_material_binds_exact_epoch_and_restricted_roles(bound_plan_fixture):
    from sqlalchemy.engine import make_url

    _, directory, runtime, _, _, _ = bound_plan_fixture
    executor = MODULE["HELPERS"]
    target = make_url("postgresql+psycopg://ar_test:synthetic@127.0.0.1/attention_router_test")
    prepared, material = executor["fixture_runtime_material"](directory, runtime, target)
    assert material["anchor_path"] == directory / "fixture-epoch" / "anchor.sqlite"
    assert not material["anchor_path"].exists()
    assert prepared["production_authorization"] is False
    assert material["environment"] == "test"
    assert len(material["passwords"]) == 2
    assert all(len(value) == 40 for value in material["passwords"].values())
    assert len(material["key"]) == 40
    with pytest.raises(RuntimeError, match="DATABASE_MISMATCH"):
        executor["fixture_runtime_material"](directory, runtime, target.set(database="other"))


@pytest.mark.parametrize("kind", ["secret", "anchor", "mount", "duplicate", "dsn"])
def test_authority_material_rejects_drift_and_wrong_transport(bound_plan_fixture, kind):
    _, directory, runtime, _, package, _ = bound_plan_fixture
    authority = runpy.run_path(str(ROOT / "ops/context-canary/existing_context_authority.py"))
    helpers = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
    path = directory / "fixture-secrets" / "context_reader_dsn"
    if kind == "secret":
        path.write_bytes(path.read_bytes() + b" ")
    elif kind == "anchor":
        (directory / "fixture-epoch" / "anchor.sqlite").write_text("not an authority")
    elif kind == "dsn":
        path.write_text(path.read_text().replace("127.0.0.1", "example.invalid"))
        package["secrets"][str(path)] = sha256(path.read_bytes()).hexdigest()
    else:
        config = json.loads((runtime / "on.json").read_text())
        mounts = config["services"]["api"]["volumes"]
        if kind == "mount":
            mounts[0]["read_only"] = True
        else:
            mounts.append(dict(mounts[-1]))
        private_json(runtime / "on.json", config)
    with pytest.raises(ValueError):
        authority["authority_inputs"](helpers, runtime, package, require_empty_anchor=True)


def test_runtime_bound_handoff_detects_anchor_replacement(bound_plan_fixture, monkeypatch):
    from test_offline_database_executor import Window, callbacks

    _, directory, runtime, _, _, _ = bound_plan_fixture
    executor = MODULE["HELPERS"]
    monkeypatch.setitem(executor["WINDOW"], "OfflineWindow", Window)
    prepared = MODULE["prepared_inputs"](directory, runtime)
    evidence = directory / "evidence.json"
    private_json(evidence, {"version": 1, "custody_sha256": "a" * 64,
                            "backup_sha256": "b" * 64, "restore_sha256": "c" * 64,
                            "no_write_gap": True})
    pins = {directory / name: executor["digest"](directory / name)
            for name in ("catalog.json", "acl.json", "scope.json")}
    phases, approvals, _ = callbacks(evidence)
    anchor = directory / "fixture-epoch" / "anchor.sqlite"
    for name in phases:
        def phase(connection, held, *, operation=name):
            held()
            receipt = {"status": "COMMITTED", "operation": operation,
                       "inputs_sha256": prepared["database_inputs_sha256"]}
            if operation == "schema_apply":
                receipt["revision"] = "0072_context_index_fence"
            elif operation == "roles_apply":
                receipt["legacy_acl_preserved"] = True
            else:
                anchor.write_bytes(b"synthetic anchor bytes, not an epoch proof")
                anchor.chmod(0o600)
                receipt.update(authority_receipt_sha256="a" * 64,
                               anchor_sha256=sha256(anchor.read_bytes()).hexdigest())
            return receipt
        phases[name] = phase
    with executor["attempt_lock"](directory) as lock:
        result = executor["_execute"](directory, control=None, target=None, evidence=evidence,
            approvals=approvals, phases=phases, reconcile=lambda *_: True, verify_lock=lock,
            canonical_inputs=pins, runtime_pin=prepared)
    helper = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))
    review = helper["review_offline_fixture_handoff"](runtime, database_directory=directory,
                                                      journal_sha256=result["journal_sha256"])
    assert review["runtime_authority_bound"] is True
    assert review["runtime_authorized"] is False
    assert review["production_authorization"] is False
    assert review["live_admission_verified"] is False
    assert not (runtime / "authority-state.json").exists()
    anchor.write_bytes(b"replacement")
    with pytest.raises(ValueError, match="OFFLINE_HANDOFF_ANCHOR_CHANGED"):
        helper["review_offline_fixture_handoff"](runtime, database_directory=directory,
                                                journal_sha256=result["journal_sha256"])



def test_resealed_restore_receipt_mismatch_refused_before_v2(bound_plan_fixture):
    _, directory, runtime, plan, _, _ = bound_plan_fixture
    path = directory / "restore-receipt.json"
    receipt = json.loads(path.read_text())
    receipt["status"] = "UNVERIFIED"
    private_json(path, receipt)
    evidence = json.loads((directory / "evidence.json").read_text())
    evidence["restore_sha256"] = sha256(path.read_bytes()).hexdigest()
    private_json(directory / "evidence.json", evidence)
    resealed = dict(plan, evidence_sha256=sha256((directory / "evidence.json").read_bytes()).hexdigest())
    with pytest.raises(RuntimeError, match="RESTORE_RECEIPT_MISMATCH"):
        MODULE["verify_bound_inputs"](directory, runtime, resealed)


def test_database_phase_review_binds_observed_boundary_and_committed_prefix(bound_plan_fixture, plan_fixture):
    _, directory, runtime, plan, _, plan_path = bound_plan_fixture
    _, _, ids, api, _, calls, _, archive, _, _ = plan_fixture
    helpers = MODULE["HELPERS"]
    def digest(value):
        return sha256(helpers["canonical"](value)).hexdigest()
    backup = runpy.run_path(str(ROOT / "ops/context-canary/offline_backup_evidence.py"))
    custody = json.loads((directory / "custody.json").read_text())
    facts = json.loads((directory / "evidence.json").read_text())
    before = custody["snapshot"]
    after = {**before, "admission_open": False, "snapshot": "101:101:"}
    boundary = {**backup["verify_continuity"](before, after),
                "bundle_sha256": digest(facts),
                "stopped_sha256": custody["stopped"]["stopped_sha256"]}
    plan_hash = sha256(plan_path.read_bytes()).hexdigest()
    prepared = MODULE["prepared_inputs"](directory, runtime)
    context = {
        "version": 1, "attempt_id": plan["attempt_id"], "plan_sha256": plan_hash,
        "evidence_sha256": plan["evidence_sha256"], "runtime_inputs_sha256": plan["inputs_sha256"],
        "database_inputs_sha256": prepared["database_inputs_sha256"], "boundary": boundary,
        "closure_snapshot": after,
        "closed_observation": {"admission_open": False, "other_backends": 0,
                               "prepared_transactions": 0, "pinned_backend": True,
                               "database_sha256": plan["database_sha256"]},
        "predecessors": [],
    }
    path = directory / "offline-phase-context.json"

    def run(operation):
        private_json(path, context)
        return MODULE["review_database_phase"](directory, root=directory, archive=archive,
            runtime_directory=runtime, operation=operation, comment_id=ids[operation])

    for operation in PHASES:
        # The old plan-only record must not authorize this distinct phase reference.
        with pytest.raises(ValueError, match="autorização privada diverge"):
            run(operation)
        ref = MODULE["database_phase_reference"](plan, plan_hash, operation, context)
        assert ref != MODULE["approval_reference"](plan_hash, operation)
        comment = api[f"issues/comments/{ids[operation]}"]
        record = json.loads(comment["body"].split("\n")[1])
        record["approval_ref"] = ref
        comment["body"] = "\x60\x60\x60json\n" + json.dumps(record) + "\n\x60\x60\x60"
        result = run(operation)
        assert result["status"] == "VERIFIED_PHASE_RECORD_REVIEW_ONLY"
        assert result["approval_ref"] == ref
        assert result["production_authorization"] is False
        assert result["custody_verified"] is False
        assert result["predecessor_provenance_verified"] is False
        assert result["phase_context_sha256"] == sha256(path.read_bytes()).hexdigest()
        receipt = {"status": "COMMITTED", "operation": operation,
                   "inputs_sha256": prepared["database_inputs_sha256"]}
        if operation == "schema_apply":
            receipt["revision"] = "0072_context_index_fence"
        elif operation == "roles_apply":
            receipt["legacy_acl_preserved"] = True
        context["predecessors"].append({
            "operation": operation, "approval_origin": "GITHUB_V2", "comment_id": ids[operation],
            "technical_acceptance_id": record["technical_acceptance_id"],
            "approval_ref": ref, "record_sha256": result["record_sha256"],
            "receipt": receipt, "receipt_sha256": digest(receipt)})
    assert calls == [operation for operation in PHASES for _ in range(2)]
    context["predecessors"] = context["predecessors"][:2]
    for field, value in (("attempt_id", "f" * 32), ("predecessors", []),
                         ("boundary", "SYNTHETIC_UNVERIFIED"),
                         ("closed_observation", {**context["closed_observation"], "admission_open": True})):
        invalid = {**context, field: value}
        with pytest.raises(RuntimeError):
            MODULE["database_phase_reference"](plan, plan_hash, "authority_apply", invalid)
    invalid = deepcopy(context)
    invalid["closure_snapshot"]["snapshot"] = "102:102:"
    with pytest.raises(RuntimeError, match="PHASE_CLOSURE_WITNESS_CHANGED"):
        MODULE["database_phase_reference"](plan, plan_hash, "authority_apply", invalid)
    invalid = deepcopy(context)
    invalid["predecessors"][0]["approval_origin"] = "SYNTHETIC_CI_ONLY"
    with pytest.raises(RuntimeError, match="PHASE_PREDECESSOR_INVALID"):
        MODULE["database_phase_reference"](plan, plan_hash, "authority_apply", invalid)
    invalid = deepcopy(context)
    invalid["predecessors"][0]["receipt"]["revision"] = "0067_vector_lock_order"
    with pytest.raises(RuntimeError, match="PHASE_PREDECESSOR_RECEIPT_CHANGED"):
        MODULE["database_phase_reference"](plan, plan_hash, "authority_apply", invalid)
