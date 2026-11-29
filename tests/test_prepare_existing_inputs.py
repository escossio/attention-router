from datetime import UTC, datetime
import json
from pathlib import Path
import runpy

import pytest
from sqlalchemy.engine import make_url

from test_existing_gateway import BASELINE
from test_existing_runtime_release import package, release, ROOT  # noqa: F401


module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "ops/context-canary/prepare_existing_inputs.py"))


def fixtures(tmp_path):
    scope = tmp_path / "scope"
    scope.write_text(json.dumps(dict(tenant="t", owner="o", binding="b", account="a")))
    scope.chmod(0o600)
    start = tmp_path / "start"
    start.write_text("2026-11-28T00:00:00+00:00")
    start.chmod(0o600)
    gateway = tmp_path / "gateway"
    gateway.write_text(BASELINE)
    baseline = "postgresql+psycopg://legacy:synthetic-secret@existing:5439/existing?sslmode=require"
    live = {"Id": "a" * 64, "Image": "sha256:" + "b" * 64, "State": {"Running": True},
            "Config": {"Env": ["APP_ENV=production", "CLIENT_SESSION_ENABLED=true", "DATABASE_URL=" + baseline]},
            "NetworkSettings": {"Networks": {"existing": {"IPAddress": "192.0.2.2"}}}}
    calls = []

    def runner(args):
        calls.append(args)
        if args[:2] == ["docker", "inspect"]:
            return json.dumps([live]).encode()
        assert args == ["ip", "-j", "route", "get", "192.0.2.2"]
        return b'[{"prefsrc":"192.0.2.1"}]'

    args = dict(scope_file=scope, start_file=start, existing_api="existing-api", gateway_apache=gateway,
                gate_directory=tmp_path / "planned-gate", output=tmp_path / "output", runner=runner,
                now=datetime(2026, 11, 28, tzinfo=UTC))
    return args, baseline, calls, live


@pytest.mark.parametrize("shared_group", [False, True])
def test_preparation_preserves_existing_transport_and_emits_only_private_artifacts(tmp_path, capsys, shared_group):
    args, baseline, calls, _ = fixtures(tmp_path)
    if shared_group:
        args.update(gate_gid=28428, gate_allowed_uids=[0, 10001])
    result = module["prepare"](**args)
    output = args["output"]
    changes = json.loads((output / "changes.json").read_text())
    if shared_group:
        assert changes["environment"]["ANDY_MAINTENANCE_GATE_GID"] == "28428"
        assert changes["environment"]["ANDY_MAINTENANCE_GATE_ALLOWED_UIDS"] == "0,10001"
    for name in ("context_reader_dsn", "context_consent_writer_dsn"):
        actual, before = make_url((output / name).read_text()), make_url(baseline)
        assert actual.set(username=before.username, password=before.password) == before
        assert actual.password != before.password and len(actual.password) == 64
        assert actual.username.startswith("andy_ctx_rd_" if name == "context_reader_dsn" else "andy_ctx_wr_")
    assert not args["gate_directory"].exists()
    assert list((output / "epoch").iterdir()) == []
    assert args["gateway_apache"].read_text() == BASELINE
    assert output.stat().st_mode & 0o777 == 0o700
    assert all(path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600)
               for path in output.iterdir())
    assert all(value == "true" for key, value in changes["environment"].items() if key.endswith("ENABLED"))
    assert "DATABASE_URL" not in changes["environment"]
    profile = json.loads((output / "context_existing_api").read_text())
    assert profile["proxy_ip"] == "192.0.2.1" and profile["server_ip"] == "192.0.2.2"
    assert profile["expires_at"] == "2026-11-29T00:00:00+00:00"
    assert profile["gateway_key"] in (output / "gateway-on.conf").read_text()
    assert "synthetic-secret" not in json.dumps(result) + json.dumps(calls) + capsys.readouterr().out
    with pytest.raises(ValueError, match="EXISTING_INPUTS_REFUSED"):
        module["prepare"](**args)


@pytest.mark.parametrize("failure", ["nat", "private-file", "scope", "inactive"])
def test_preparation_refuses_ambiguous_existing_transport_before_creating_output(tmp_path, failure):
    args, _, _, live = fixtures(tmp_path)
    if failure == "nat":
        live["NetworkSettings"]["Networks"]["existing"]["IPAddress"] = "192.0.2.9"
    elif failure == "private-file":
        args["scope_file"].chmod(0o644)
    elif failure == "scope":
        args["scope_file"].write_text('{"tenant":"t"}')
    else:
        live["State"]["Running"] = False
    with pytest.raises(ValueError, match="EXISTING_INPUTS_REFUSED"):
        module["prepare"](**args)
    assert not args["output"].exists()


def test_generated_candidate_seals_on_but_initial_install_remains_off(package, tmp_path):  # noqa: F811
    directory, _, operations, _, _ = package
    inputs = tmp_path / "inputs"
    inputs.mkdir(mode=0o700)
    args, _, _, _ = fixtures(inputs)
    module["prepare"](**args)
    final = tmp_path / "with-generated-inputs"
    release.prepare(root=ROOT, container="existing-api", changes=args["output"] / "changes.json",
                    artifact="ghcr.io/escossio/attention-router@sha256:" + "3" * 64,
                    archive=tmp_path / "image.tar", output=final,
                    compatibility=tmp_path / "compatibility.json", gateway=args["output"] / "gateway.json")
    on = release.read(final / "on.json")["services"]["api"]["environment"]
    off = release.read(final / "off.json")["services"]["api"]["environment"]
    assert all(on[name] == "true" and off[name] == "false" for name in release.FLAGS)
    assert release.read(final / "state.json")["state"] == "PREPARED"
    assert release.STATES["runtime_apply"][1:] == ("OFF", "off.json")
    assert all("up" not in command and "graceful" not in command for command in operations)
