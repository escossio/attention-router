"""Regression proof for temporary-server readiness in the restore worker."""
from pathlib import Path
import runpy
import subprocess

import pytest

MODULE = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                            "ops/context-canary/restore_existing_backup_worker.py"))


@pytest.mark.parametrize(("mode", "expected", "pid_calls", "sql_calls"), [
    ("delayed", 0, 4, 2),
    ("temporary_only", 1, 60, 0),
    ("sql_unavailable", 1, 60, 60),
])
def test_readiness_requires_final_process_and_control_database(
    tmp_path, mode, expected, pid_calls, sql_calls,
):
    # Real shell, simulated executable results; no Docker or database access.
    commands = {
        "cat": """#!/bin/sh
n=$(wc -l < "$FIXTURE_DIR/pid.log")
printf 'check\\n' >> "$FIXTURE_DIR/pid.log"
case "$FIXTURE_MODE" in
  temporary_only) echo bash ;;
  delayed) if [ "$n" -lt 2 ]; then echo bash; else echo postgres; fi ;;
  *) echo postgres ;;
esac
""",
        "psql": """#!/bin/sh
n=$(wc -l < "$FIXTURE_DIR/sql.log")
printf 'check\\n' >> "$FIXTURE_DIR/sql.log"
[ "$PGPASSWORD" = synthetic-password ] || exit 3
[ "$*" = "-X -w -h 127.0.0.1 -p 5432 -U fixture -d andy_restore_control -Atqc SELECT 1" ] || exit 4
[ "$FIXTURE_MODE" = delayed ] && [ "$n" -ge 1 ]
""",
        "sleep": "#!/bin/sh\nexit 0\n",
    }
    for name, source in commands.items():
        path = tmp_path / name
        path.write_text(source)
        path.chmod(0o700)
    for name in ("pid.log", "sql.log"):
        (tmp_path / name).touch()
    env = {"PATH": str(tmp_path) + ":/usr/bin:/bin",
           "FIXTURE_DIR": str(tmp_path), "FIXTURE_MODE": mode,
           "POSTGRES_USER": "fixture", "POSTGRES_DB": "andy_restore_control",
           "POSTGRES_PASSWORD": "synthetic-password"}
    result = subprocess.run(["/bin/sh", "-c", MODULE["FINAL_SERVER_READY"]],
                            env=env, capture_output=True, timeout=10, check=False)
    assert result.returncode == expected
    assert len((tmp_path / "pid.log").read_text().splitlines()) == pid_calls
    assert len((tmp_path / "sql.log").read_text().splitlines()) == sql_calls
    assert result.stdout == result.stderr == b""


def test_final_server_probe_stays_inside_fixture(monkeypatch):
    calls = []
    monkeypatch.setitem(MODULE["wait_for_final_server"].__globals__,
                        "command", lambda args: calls.append(args))
    MODULE["wait_for_final_server"]("fixture-id")
    assert calls == [["docker", "exec", "fixture-id", "sh", "-c",
                      MODULE["FINAL_SERVER_READY"]]]
