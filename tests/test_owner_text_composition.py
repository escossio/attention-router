"""Composition admission only; no production settings are selected operationally."""
import pytest
from fastapi import FastAPI

from attention_router.web import private_context as runtime


def test_existing_api_default_off_opens_nothing(monkeypatch):
    monkeypatch.setattr(runtime.settings, "owner_direct_text_query_enabled", False)
    monkeypatch.setattr(runtime, "_prepare", lambda **kw: pytest.fail("authority opened while OFF"))
    app = FastAPI()
    assert not runtime.install_owner_text_query(app, object())
    assert all(route.path != runtime.QUERY_PATH for route in app.routes)


def test_switch_cannot_dispense_canary_or_production_guard(monkeypatch):
    monkeypatch.setattr(runtime.settings, "owner_direct_text_query_enabled", True)
    monkeypatch.setattr(runtime.settings, "app_env", "production")
    monkeypatch.setattr(runtime.settings, "staged_context_private_canary_enabled", False)
    monkeypatch.setattr(runtime, "_secret", lambda name: pytest.fail("secret read before gate"))
    with pytest.raises(ValueError, match="GATE_INCOMPLETE"):
        runtime.install_owner_text_query(FastAPI(), object())
    monkeypatch.setattr(runtime.settings, "app_env", "test")
    with pytest.raises(ValueError, match="GATE_INCOMPLETE"):
        runtime.install_owner_text_query(FastAPI(), object())


def test_existing_api_passes_its_session_service_to_the_composition(monkeypatch):
    monkeypatch.setattr(runtime.settings, "owner_direct_text_query_enabled", True)
    monkeypatch.setattr(runtime.settings, "context_source_consent_api_enabled", False)
    sessions = object()
    disposed = []
    async def endpoint(scope, receive, send):
        raise AssertionError("This test does not query or disclose data")
    def prepare(**kwargs):
        assert kwargs == {"owner_text": True, "client_sessions": sessions}
        return endpoint, lambda: None, lambda: disposed.append(True)
    monkeypatch.setattr(runtime, "_prepare", prepare)
    app = FastAPI()
    assert runtime.install_owner_text_query(app, sessions)
    route = next(route for route in app.routes if route.path == runtime.QUERY_PATH)
    assert route.endpoint is endpoint and "POST" in route.methods
    assert len(app.router.on_shutdown) == 1
    app.router.on_shutdown[0]()
    assert disposed == [True]
