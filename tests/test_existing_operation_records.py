from datetime import timedelta
from pathlib import Path
import runpy

import pytest

from test_github_promotion import (  # noqa: F401
    HEAD, NOW, TREE, gate, release, single_owner_release,
)


module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "ops/context-canary/existing_operation_records.py"))


@pytest.fixture()
def publication(single_owner_release, monkeypatch, tmp_path):  # noqa: F811
    _, _, api, _, _, _, _ = single_owner_release
    plan = {"version": 1, "pr": 5, "head": HEAD, "tree": TREE, "operations": ["schema_apply"]}
    authorization = {"version": 1, "owner": "escossio", "plan_sha256": "f" * 64,
        "confirmation": module["CONFIRM"], "authorized_at": NOW.isoformat(),
        "expires_at": (NOW + timedelta(hours=1)).isoformat(), "operations": ["schema_apply"]}
    phase = {"operation": "schema_apply", "approval_ref": "a" * 64, "artifact": "a" * 64}
    current = [NOW]
    posts, journal = [], []
    original_verify = gate["verify"]
    verifier = {**gate, "verify": lambda *a, **kw: original_verify(*a, **kw, now=current[0])}
    monkeypatch.setattr(module["runpy"], "run_path", lambda *a: verifier)
    monkeypatch.setitem(module["evidence"].__globals__, "source_digest", lambda root: "a" * 64)

    def post(value):
        number = 1000 + len(posts)
        comment = {"id": number, "user": api["@authenticated-user"], "body": value,
                   "issue_url": "https://api.github.com/repos/escossio/attention-router/issues/428",
                   "created_at": current[0].isoformat(), "updated_at": current[0].isoformat()}
        api[f"issues/comments/{number}"] = comment
        posts.append(comment)
        return comment

    def invoke(**changes):
        args = dict(root=tmp_path, plan=plan, plan_sha256="f" * 64, authorization=authorization,
                    phase=phase, journal=journal.append, preflight=lambda: dict(phase),
                    fetch=lambda name, **kw: api[name], publish_comment=post,
                    clock=lambda: current[0], wait=lambda seconds: current.__setitem__(0, current[0] + timedelta(seconds=seconds)))
        return module["materialize"](**{**args, **changes})

    return invoke, authorization, phase, posts, journal, api


def test_dry_run_never_posts_or_writes_journal(publication):
    invoke, _, _, posts, journal, _ = publication
    assert invoke()["status"] == "DRY_RUN_NO_PUBLICATION"
    assert posts == journal == []


def test_explicit_publication_creates_real_distinct_records_then_unmodified_verifier(publication):
    invoke, _, _, posts, journal, _ = publication
    result = invoke(publish=True)
    assert result == {"status": "VERIFIED", "comment_id": 1001, "technical_comment_id": 1000}
    assert len(posts) == 2 and posts[0]["created_at"] < posts[1]["created_at"]
    assert journal[0]["state"] == "TECHNICAL_POST_STARTED" and journal[-1]["state"] == "VERIFIED"
    assert "automated_evidence_not_independent_human_review" in posts[0]["body"]


@pytest.mark.parametrize("change", [
    {"confirmation": "prepare only"}, {"owner": "other"}, {"plan_sha256": "b" * 64},
    {"operations": ["schema_rollback"]}, {"expires_at": NOW.isoformat()},
    {"expires_at": (NOW + timedelta(days=2)).isoformat()},
])
def test_no_publication_without_exact_bounded_owner_authorization(publication, change):
    invoke, authorization, _, posts, journal, _ = publication
    authorization.update(change)
    with pytest.raises(ValueError):
        invoke(publish=True)
    assert posts == journal == []


def test_phase_ref_must_be_rederived_before_publication(publication):
    invoke, _, phase, posts, journal, _ = publication
    with pytest.raises(ValueError, match="PHASE_EVIDENCE_CHANGED"):
        invoke(publish=True, preflight=lambda: {**phase, "approval_ref": "b" * 64})
    assert posts == journal == []


def test_changed_owner_github_identity_refuses_before_post(publication):
    invoke, _, _, posts, journal, api = publication
    api["@authenticated-user"] = {"login": "other", "id": 23, "type": "User"}
    with pytest.raises(ValueError):
        invoke(publish=True)
    assert posts == journal == []


def test_publication_timeout_leaves_started_journal_without_retry(publication):
    invoke, _, _, posts, journal, _ = publication
    def uncertain(value):
        raise TimeoutError("synthetic timeout")
    with pytest.raises(TimeoutError):
        invoke(publish=True, publish_comment=uncertain)
    assert posts == [] and journal == [{"state": "TECHNICAL_POST_STARTED", "operation": "schema_apply"}]


def test_offline_phase_bridge_requires_attempt_and_live_reference(monkeypatch, tmp_path):
    """A fixture checks the bridge only; it creates no operational authority."""
    plan = {"attempt_id": "a" * 32, "runner_sha256": "b" * 64,
            "oci_manifest_sha256": "c" * 64}
    source = {"PHASES": ("schema_apply", "roles_apply", "authority_apply"),
              "database_phase_reference": lambda *args: "d" * 64}
    monkeypatch.setitem(module["offline_database_phase"].__globals__,
                        "offline_database_preflight",
                        lambda *args: (plan, "e" * 64, {}, {"operations": ["schema_apply"]},
                                       {"IMAGE": "ghcr.io/example/image"}))
    monkeypatch.setattr(module["runpy"], "run_path", lambda *args: source)
    calls = []
    monkeypatch.setitem(module["offline_database_phase"].__globals__,
                        "materialize", lambda **kwargs: calls.append(kwargs) or {"status": "DRY_RUN_NO_PUBLICATION"})
    args = {"directory": tmp_path, "runtime_directory": tmp_path,
            "authorization_path": tmp_path, "archive": tmp_path,
            "operation": "schema_apply", "context": {"attempt_id": "a" * 32},
            "approval_ref": "d" * 64, "journal": lambda event: None,
            "preflight": lambda: {"operation": "schema_apply", "approval_ref": "d" * 64,
                                  "artifact": "b" * 64}}
    assert module["offline_database_phase"](**args)["status"] == "DRY_RUN_NO_PUBLICATION"
    assert calls[0]["publish"] is False
    with pytest.raises(ValueError, match="OFFLINE_PHASE_BINDING_INVALID"):
        module["offline_database_phase"](**{**args, "context": {"attempt_id": "f" * 32}})
    with pytest.raises(ValueError, match="OFFLINE_LIVE_PHASE_CHANGED"):
        module["offline_database_phase"](**{**args, "preflight": lambda: {}})
    assert len(calls) == 1
