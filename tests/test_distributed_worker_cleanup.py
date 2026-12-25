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
HARNESS = Path(__file__).resolve().parents[1] / "scripts/postgres_test_harness.sh"


@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"FAKE_INSPECT_FAIL": "1", "FAKE_LIST_FAIL": "1"}, 70),
        ({"FAKE_INSPECT_FAIL": "1", "FAKE_LIST_PRESENT": "1"}, 70),
        ({"FAKE_INSPECT_FAIL": "1"}, 0),
    ],
)
def test_harness_inspect_error_is_not_absence(tmp_path, override, expected):
    source = HARNESS.read_text()
    handler = source[source.index("cleanup() {\n"):source.index("trap cleanup EXIT")]
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/usr/bin/env bash\n"
        'echo "$*" >> "$FAKE_LOG"\n'
        'case "$1" in\n'
        '  info) exit 0;;\n'
        '  inspect) [[ "${FAKE_INSPECT_FAIL:-0}" != 1 ]] || exit 1; echo "container-id|test-pg";;\n'
        '  ps) [[ "${FAKE_LIST_FAIL:-0}" != 1 ]] || exit 1; '
        '[[ "${FAKE_LIST_PRESENT:-0}" != 1 ]] || echo test-pg;;\n'
        '  network) case "$2" in inspect) [[ "${FAKE_INSPECT_FAIL:-0}" != 1 ]] '
        '|| exit 1; echo "network-id|test-pg";; ls) [[ "${FAKE_LIST_FAIL:-0}" != 1 ]] '
        '|| exit 1; [[ "${FAKE_LIST_PRESENT:-0}" != 1 ]] || echo test-net;; '
        'rm) exit 0;; esac;;\n'
        '  rm) exit 0;;\n'
        'esac\n'
    )
    docker.chmod(0o700)
    commands = tmp_path / "docker-commands"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
           "FAKE_LOG": str(commands), **override}
    script = ('PG=test-pg\nRUNNER=test-runner\nNETWORK=test-net\n'
              + handler + 'trap cleanup EXIT\nexit 0\n')
    result = subprocess.run(
        ["bash", "-c", script], env=env, text=True, capture_output=True, check=False,
    )
    assert result.returncode == expected, result.stderr


@pytest.mark.parametrize(
    ("scenario", "expected", "override", "action"),
    [
        ("success", 0, {}, "exit 0"),
        ("failed_test", 1, {}, "exit 1"),
        ("cleanup_failure", 70, {"FAKE_RM_FAIL": "1"}, "exit 0"),
        ("daemon_loss", 70, {"FAKE_INFO_FAIL": "1"}, "exit 0"),
        ("inspect_error", 70, {"FAKE_INSPECT_FAIL": "1", "FAKE_PS_FAIL": "1"}, "exit 0"),
        ("inspect_present", 70, {"FAKE_INSPECT_FAIL": "1", "FAKE_PS_PRESENT": "1"}, "exit 0"),
        ("confirmed_absent", 0, {"FAKE_INSPECT_FAIL": "1"}, "exit 0"),
        ("foreign_owner", 70, {"FAKE_FOREIGN_OWNER": "1"}, "exit 0"),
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
        '  inspect) [[ "${FAKE_INSPECT_FAIL:-0}" != 1 ]] || exit 1; '
        'if [[ "${FAKE_FOREIGN_OWNER:-0}" == 1 ]]; then echo foreign; '
        'else echo "container-id|test-run"; fi;;\n'
        '  ps) [[ "${FAKE_PS_FAIL:-0}" != 1 ]] || exit 1; '
        '[[ "${FAKE_PS_PRESENT:-0}" != 1 ]] || echo test-pg;;\n'
        '  logs) exit 0;;\n'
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
        "RUN_ID": "test-run",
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
    if scenario not in {"daemon_loss", "inspect_error", "inspect_present", "confirmed_absent", "foreign_owner"}:
        assert "rm -fv container-id" in commands.read_text().splitlines()
