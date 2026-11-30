"""Guard regressions for shared transactional primitives and CI composition."""
from pathlib import Path
import runpy
import socket
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "ops/context-canary"
E = runpy.run_path(str(OPS / "execute_offline_database.py"))
S = runpy.run_path(str(OPS / "release_schema.py"))
R = runpy.run_path(str(OPS / "release_roles.py"))


def test_offline_canonical_entrypoint_refuses_control_plane(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "agt01")
    with pytest.raises(RuntimeError, match="CANONICAL_FIXTURE_CI_ONLY"):
        E["execute_canonical_fixture"](None, control=None, target=None,
            evidence=None, approvals=None, key=b"", passwords={})


def test_offline_canonical_entrypoint_refuses_nonfixture_database(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "ci03")
    target = SimpleNamespace(engine=SimpleNamespace(url=SimpleNamespace(
        host="127.0.0.1", database="attention_router", username="ar_test")))
    with pytest.raises(RuntimeError, match="CANONICAL_FIXTURE_REQUIRED"):
        E["execute_canonical_fixture"](None, control=None, target=target,
            evidence=None, approvals=None, key=b"", passwords={})


@pytest.mark.parametrize("action", ["apply", "rollback"])
def test_shared_primitives_require_existing_transaction(action):
    conn = SimpleNamespace(in_transaction=lambda: False)
    with pytest.raises(RuntimeError, match="MIGRATION_TRANSACTION_REQUIRED"):
        S["_migrate_in_transaction"](conn, root=ROOT, action=action)
    with pytest.raises(RuntimeError, match="ROLES_RELEASE_TRANSACTION_REQUIRED"):
        R["_execute_role_ddl"](conn, ddl="", names=(), plan={}, action=action)
