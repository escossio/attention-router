import asyncio
from datetime import UTC, datetime, timedelta
import json
from types import SimpleNamespace

import httpx
import pytest
from starlette.applications import Starlette
from starlette.routing import Route

from attention_router.api.v1.client_context_staged import StagedContextEndpoint
from attention_router.web.context_existing_ingress import (
    ExistingApiAdmission, HEADER, PATHS, QUERY_PATH, existing_reader_url,
)


@pytest.fixture
def profile(tmp_path):
    value = dict(version=1, proxy_ip="192.0.2.1", server_ip="192.0.2.2", server_port=18100,
                 expires_at=(datetime.now(UTC) + timedelta(minutes=20)).isoformat(),
                 gateway_key="a" * 64)
    path = tmp_path / "profile"
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    return path, value


def scope(value, **changes):
    return dict(type="http", method="POST", path=QUERY_PATH, root_path="", query_string=b"",
                client=(value["proxy_ip"], 50000), server=(value["server_ip"], value["server_port"]),
                headers=[(HEADER, value["gateway_key"].encode())], **changes)


def test_exact_gateway_is_required_even_with_forwarded_loopback(profile):
    path, value = profile
    guard = ExistingApiAdmission.load(path)
    admitted = scope(value)
    assert guard(admitted)
    for field, bad in (("client", ("192.0.2.3", 50000)), ("server", ("192.0.2.3", 18100)),
                       ("server", (value["server_ip"], 18101)), ("method", "GET"),
                       ("query_string", b"scope=all"), ("path", QUERY_PATH + "/"),
                       ("path", "/api/v1/client/commands"), ("root_path", "/forward")):
        request = dict(admitted, **{field: bad})
        request["headers"] += [(b"x-forwarded-for", b"127.0.0.1"), (b"host", b"127.0.0.1")]
        assert not guard(request)
    assert all(guard(dict(admitted, path=p)) for p in PATHS)


@pytest.mark.parametrize("headers", [[], [(HEADER, b"wrong")], [(HEADER, b"a" * 64)] * 2])
def test_missing_wrong_duplicate_gateway_header_refused(profile, headers):
    path, value = profile
    assert not ExistingApiAdmission.load(path)(dict(scope(value), headers=headers))


@pytest.mark.parametrize("change", [
    {"proxy_ip": "0.0.0.0"}, {"server_ip": "192.0.2.0/24"}, {"server_port": True},
    {"gateway_key": "short"}, {"version": True}, {"unexpected": True},
    {"expires_at": "2020-01-01T00:00:00+00:00"},
    {"expires_at": "2999-01-01T00:00:00+00:00"},
    {"expires_at": "2999-01-01T00:00:00"},
])
def test_invalid_profile_fails_without_echo(profile, change):
    path, value = profile
    path.write_text(json.dumps(dict(value, **change)))
    with pytest.raises(ValueError, match="^CONTEXT_EXISTING_INGRESS_INVALID$"):
        ExistingApiAdmission.load(path)


def test_private_file_and_expiration_enforced(profile, tmp_path):
    path, value = profile
    path.chmod(0o644)
    with pytest.raises(ValueError):
        ExistingApiAdmission.load(path)
    path.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        ExistingApiAdmission.load(link)
    guard = ExistingApiAdmission.load(path)
    assert value["gateway_key"] not in repr(guard)
    expired = ExistingApiAdmission(guard.proxy_ip, guard.server_ip, guard.server_port,
                                   datetime.now(UTC) - timedelta(seconds=1), guard.gateway_key)
    assert not expired(scope(value))
    path.write_text('{"version":1,"version":1}')
    with pytest.raises(ValueError):
        ExistingApiAdmission.load(path)


def test_existing_database_target_pinned_and_private_role_preserved():
    # Synthetic credentials; never load a production DSN in this test.
    base = "postgresql+psycopg://legacy:synthetic@db.internal:5432/andy"
    reader = "andy_ctx_rd_" + "a" * 12
    allowed = f"postgresql+psycopg://{reader}:synthetic@db.internal:5432/andy"
    assert existing_reader_url(allowed.encode(), reader, base).username == reader
    for bad in (allowed.replace(reader, "legacy"), allowed.replace("db.internal", "other"),
                allowed.replace("/andy", "/other"), allowed.replace(":5432", ":5433"),
                allowed.replace(":synthetic@", "@"), allowed + "?options=-crole=postgres",
                allowed + "?host=/run/postgresql", "invalid protected dsn"):
        with pytest.raises(ValueError, match="^CONTEXT_EXISTING_DATABASE_INVALID$"):
            existing_reader_url(bad.encode(), reader, base)
    tls = "?sslmode=verify-full&sslrootcert=/run/secrets/ca"
    assert existing_reader_url((allowed + tls).encode(), reader, base + tls).query["sslmode"] == "verify-full"
    with pytest.raises(ValueError):
        existing_reader_url(allowed.encode(), reader, base + tls)


def test_gateway_hop_is_checked_before_query_and_does_not_replace_canary(profile, monkeypatch):
    path, value = profile
    calls = []
    def read(**kwargs):
        calls.append(kwargs["bearer"])
        kwargs["deliver"](b'{"synthetic":true}')
    endpoint = StagedContextEndpoint(SimpleNamespace(query_and_deliver=read),
                                     admission=ExistingApiAdmission.load(path))
    app = Starlette(routes=[Route(QUERY_PATH, endpoint, methods=["POST"])])
    async def probe():
        transport = httpx.ASGITransport(app, client=(value["proxy_ip"], 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://192.0.2.2:18100") as client:
            body = {"scope_ref": "ctx_" + "b" * 64, "question": "pergunta sintética"}
            assert (await client.post(QUERY_PATH, json=body)).status_code == 404
            headers = {HEADER.decode(): value["gateway_key"], "Authorization": "Bearer synthetic"}
            assert (await client.post(QUERY_PATH, json=body, headers=headers)).status_code == 200
            monkeypatch.setattr("attention_router.api.v1.client_context_staged.canary_configured", lambda: False)
            assert (await client.post(QUERY_PATH, json=body, headers=headers)).status_code == 404
    asyncio.run(probe())
    assert calls == ["synthetic"]


def test_private_endpoint_does_not_accept_existing_gateway_key(profile, monkeypatch):
    from attention_router.api.v1 import client_context_staged as staged
    path, value = profile
    monkeypatch.setattr(staged.settings, "app_env", "production")
    monkeypatch.setattr(staged, "canary_configured", lambda: True)
    endpoint = StagedContextEndpoint(SimpleNamespace(query_and_deliver=lambda **kw: pytest.fail("private reader exposed")))
    app = Starlette(routes=[Route(QUERY_PATH, endpoint, methods=["POST"])])
    async def probe():
        transport = httpx.ASGITransport(app, client=(value["proxy_ip"], 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://192.0.2.2:18100") as client:
            result = await client.post(QUERY_PATH, headers={HEADER.decode(): value["gateway_key"]})
            assert result.status_code == 404 and result.content == b""
    asyncio.run(probe())
