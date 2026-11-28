from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest


module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "ops/context-canary/existing_context_authority.py"))


def test_role_password_is_locally_scram_encoded_before_sql():
    raw = "synthetic-only-password-never-sent-in-sql"
    verifier = b"SCRAM-SHA-256$synthetic-verifier"
    seen = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, statement):
            seen.append(statement.as_string())

    def encrypt(password, user, algorithm):
        assert password == raw.encode() and user == b"andy_ctx_rd_synthetic"
        assert algorithm == b"scram-sha-256"
        return verifier

    connection = SimpleNamespace(cursor=Cursor, pgconn=SimpleNamespace(encrypt_password=encrypt))
    module["set_role_passwords"](connection, {"andy_ctx_rd_synthetic": raw})
    assert len(seen) == 1 and raw not in seen[0] and verifier.decode() in seen[0]


def test_role_password_refuses_non_scram_result():
    connection = SimpleNamespace(cursor=lambda: _UnusedCursor(),
                                 pgconn=SimpleNamespace(encrypt_password=lambda *a: b"md5invalid"))
    with pytest.raises(ValueError, match="SCRAM_REQUIRED"):
        module["set_role_passwords"](connection, {"andy_ctx_rd_synthetic": "synthetic-only"})


class _UnusedCursor:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, statement):
        raise AssertionError("No SQL may run with a non-SCRAM result")
