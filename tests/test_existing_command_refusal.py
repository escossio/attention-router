"""A failed Docker child exposes only its code, never private output or args."""

from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
runtime = runpy.run_path(str(ROOT / "ops/context-canary/existing_runtime_release.py"))


@pytest.mark.parametrize("code", [1, 73, 125, -15])
def test_failed_child_preserves_code_without_private_process_data(monkeypatch, code):
    marker = "synthetic-private-process-data"
    monkeypatch.setattr(runtime["subprocess"], "run", lambda *a, **k: SimpleNamespace(
        returncode=code, stdout=marker.encode(), stderr=marker.encode(), args=[marker]))
    with pytest.raises(ValueError, match="^EXISTING_RUNTIME_COMMAND_REFUSED$") as captured:
        runtime["command"](["docker", marker])
    error = captured.value
    assert error.returncode == code
    assert error.args == ("EXISTING_RUNTIME_COMMAND_REFUSED",)
    assert vars(error) == {"returncode": code}
    assert marker not in str(error)


def test_successful_child_contract_stays_unchanged(monkeypatch):
    monkeypatch.setattr(runtime["subprocess"], "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout=b"synthetic-result", stderr=b""))
    assert runtime["command"](["docker", "inspect", "synthetic"]) == b"synthetic-result"
