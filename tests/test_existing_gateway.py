from pathlib import Path
import runpy

import pytest


module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "ops/context-canary/existing_gateway.py"))
BASELINE = '''<VirtualHost 127.0.0.1:18103>
    RewriteEngine On
    RewriteCond %{QUERY_STRING} .+
    RewriteRule ^ - [R=404,END]
    RewriteRule ^/api/v1/client/commands$ http://192.0.2.2:18100/api/v1/client/commands [P,END,E=CLIENT_API_ROUTE:command-list]
    # Every other path/method is rejected here and never reaches the API.
    RewriteRule ^ - [R=404,END]
</VirtualHost>
'''


def test_gateway_adds_only_exact_routes_and_preserves_all_old_rules():
    render = module["render"]
    result = render(BASELINE, b"a" * 64)
    before, after = BASELINE.split(module["FINAL_REFUSAL"])
    assert result.startswith(before) and result.endswith(module["FINAL_REFUSAL"] + after)
    assert "ProxyPass " not in result and "RequestHeader unset X-Andy-Context-Gateway early" in result
    assert result.count("RequestHeader set X-Andy-Context-Gateway") == 4
    assert result.count("RewriteCond %{REQUEST_METHOD} !^POST$") == 4
    assert result.count("RewriteCond %{HTTP:Transfer-Encoding} .+ [NC]") == 4
    for path in module["PATHS"]:
        assert f"http://192.0.2.2:18100{path} [P,END," in result
    assert "LimitRequestBody 8192" in result and result.count("LimitRequestBody 4096") == 3
    # mod_rewrite > compares strings: it rejects e.g. 900 bytes against 8192.
    # Apache LimitRequestBody and the ASGI byte limit enforce actual sizes.
    assert "RewriteCond %{HTTP:Content-Length} >" not in result
    with pytest.raises(ValueError):
        render(result, b"a" * 64)


@pytest.mark.parametrize("before", [BASELINE.replace("commands$", "other$"),
    BASELINE.replace("%{QUERY_STRING} .+", "%{QUERY_STRING} ^$"),
    BASELINE.replace(module["FINAL_REFUSAL"], "# different"), BASELINE + "</VirtualHost>"])
def test_gateway_refuses_unrecognized_baselines(before):
    with pytest.raises(ValueError):
        module["render"](before, b"a" * 64)


def test_prepare_is_private_and_never_overwrites(tmp_path):
    source, key, output = [tmp_path / name for name in ("source", "key", "output")]
    source.write_text(BASELINE)
    key.write_bytes(b"a" * 64)
    key.chmod(0o600)
    receipt = module["prepare"](source, key, output)
    assert set(receipt) == {"before_sha256", "after_sha256"}
    assert output.stat().st_mode & 0o777 == 0o600
    assert source.read_text() == BASELINE
    with pytest.raises(FileExistsError):
        module["prepare"](source, key, output)
