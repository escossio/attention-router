"""Exercise the installed worker's exit handler without Docker or CI dispatch."""

import json
import os
from pathlib import Path
import shlex
import subprocess

import pytest


RUNNER = (
    Path(__file__).resolve().parents[1]
    / "ops/provisioning/distributed-ci-lab/worker/andy-ci-run"
)


@pytest.mark.parametrize(
    ("scenario", "expected", "override", "action"),
    [
        ("success", 0, {}, "exit 0"),
        ("failed_test", 1, {}, "exit 1"),
        ("cleanup_failure", 70, {"FAKE_RM_FAIL": "1"}, "exit 0"),
        ("daemon_loss", 70, {"FAKE_INFO_FAIL": "1"}, "exit 0"),
        ("interrupted", 143, {}, "kill -TERM $$"),
        ("interrupted_int", 130, {}, "kill -INT $$"),
    ],
)
def test_worker_cleanup_receipt_never_passes_an_interruption(
    tmp_path, scenario, expected, override, action,
):
    source = RUNNER.read_text()
    start = source.index("finish() {\n")
    end = source.index("\nif [[ ! -d \"$MIRROR\" ]]", start)
    handler = source[start:end]
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/usr/bin/env bash\n"
        'echo "$*" >> "$FAKE_LOG"\n'
        'case "$1" in\n'
        '  info) [[ "${FAKE_INFO_FAIL:-0}" != 1 ]];;\n'
        '  inspect|logs) exit 0;;\n'
        '  rm) [[ "${FAKE_RM_FAIL:-0}" != 1 ]];;\n'
        "esac\n"
    )
    docker.chmod(0o700)
    receipt = tmp_path / "receipt.json"
    commands = tmp_path / "docker-commands"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "FAKE_LOG": str(commands),
        **override,
    }
    variables = {
        "PG_NAME": "test-pg",
        "PG_ATTEMPT": "1",
        "WORK": str(tmp_path / "no-work"),
        "MIRROR": str(tmp_path / "no-mirror"),
        "LOG": str(tmp_path / "no-log"),
        "RESULT": str(receipt),
        "REPOSITORY": "attention-router",
        "SHA": "a" * 40,
        "SUITE": "postgres",
        "STARTED_AT": "2026-12-25T00:00:00+00:00",
    }
    prefix = "".join(f"{key}={shlex.quote(value)}\n" for key, value in variables.items())
    script = prefix + "START_EPOCH=$(date +%s)\n" + handler + "\n" + action + "\n"
    result = subprocess.run(
        ["bash", "-c", script], env=env, text=True, capture_output=True, check=False,
    )
    assert result.returncode == expected, result.stderr
    assert json.loads(receipt.read_text())["status"] == (
        "PASS" if expected == 0 else "FAIL"
    )
    if scenario != "daemon_loss":
        assert "rm -fv test-pg" in commands.read_text().splitlines()
