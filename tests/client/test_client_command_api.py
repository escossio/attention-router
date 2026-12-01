from contextlib import nullcontext
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from attention_router.api.v1.client_command import build_client_command_router
from attention_router.application.client_command import (
    ClientCommandAuthorityRejected,
    ClientCommandConflict,
    ClientCommandView,
)


NOW = datetime(2026, 9, 22, 10, 30, tzinfo=UTC)
COMMANDS = "/api/v1/client/commands"
VOICE = "/api/v1/client/commands/voice"


class FakeSession:
    def begin_nested(self):
        return nullcontext()


class FakeService:
    def __init__(self):
        self.error = None
        self.calls = []

    def submit_text(self, session, **kwargs):
        self.calls.append(("submit", session, kwargs))
        if self.error:
            raise self.error
        return command()

    def submit_voice(self, session, **kwargs):
        self.calls.append(("voice", session, kwargs))
        if self.error:
            raise self.error
        return command(
            modality="VOICE",
            input_text="pare",
        )

    def transcribe_draft(self, session, **kwargs):
        self.calls.append(("dictation", session, kwargs))
        if self.error:
            raise self.error
        return "pare"

    def list_recent(self, session, **kwargs):
        self.calls.append(("list", session, kwargs))
        if self.error:
            raise self.error
        return (command(),)


def command(
    *,
    modality: str = "TEXT",
    input_text: str = "pare",
):
    return ClientCommandView(
        command_id="cmd_test",
        client_request_id="req_test",
        modality=modality,
        input_text=input_text,
        state="COMPLETED",
        normalized_action="SET_AUTOMATIC_RESPONSES_ENABLED",
        response_text="Andy pausada.",
        error_code=None,
        created_at=NOW,
        processed_at=NOW,
    )


@pytest.fixture
def client():
    service = FakeService()
    session = FakeSession()

    def get_session():
        yield session

    app = FastAPI()
    app.include_router(
        build_client_command_router(
            get_session=get_session,
            service=service,
        )
    )
    return TestClient(app), service, session


def auth():
    return {"Authorization": "Bearer " + "cst_" + "x" * 43}


def test_submit_and_list_wire_shapes(client):
    http, service, session = client

    submitted = http.post(
        COMMANDS,
        headers=auth(),
        json={"client_request_id": "req_test", "text": "pare"},
    )
    assert submitted.status_code == 200
    assert submitted.json()["state"] == "COMPLETED"
    assert submitted.json()["input_text"] == "pare"
    assert service.calls[-1][0] == "submit"
    assert service.calls[-1][1] is session
    assert service.calls[-1][2]["text"] == "pare"

    listed = http.get(COMMANDS, headers=auth())
    assert listed.status_code == 200
    assert listed.json()["contract_version"] == "1"
    assert listed.json()["commands"][0]["command_id"] == "cmd_test"


def test_runtime_openapi_matches_frozen_command_contract(client):
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    frozen = json.loads(
        (root / "contracts/client/v1/client-api.openapi.json").read_text(
            encoding="utf-8"
        )
    )
    runtime = client[0].app.openapi()
    for path, method in (
        (COMMANDS, "post"),
        (COMMANDS, "get"),
        (VOICE, "post"),
    ):
        assert (
            runtime["paths"][path][method]["operationId"]
            == frozen["paths"][path][method]["operationId"]
        )
        assert (
            runtime["paths"][path][method]["security"]
            == frozen["paths"][path][method]["security"]
        )
    assert set(
        runtime["components"]["schemas"]["ClientCommandView"]
        ["properties"]["state"]["enum"]
    ) == set(
        frozen["components"]["schemas"]["ClientCommandView"]
        ["properties"]["state"]["enum"]
    )


def test_client_cannot_select_authority_fields(client):
    http, _, _ = client
    response = http.post(
        COMMANDS,
        headers=auth(),
        json={
            "client_request_id": "req_test",
            "text": "pare",
            "tenant_id": "attacker",
            "human_identity_id": "attacker",
            "device_id": "attacker",
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (
            ClientCommandAuthorityRejected(),
            403,
            "CLIENT_COMMAND_AUTHORITY_REJECTED",
        ),
        (
            ClientCommandConflict(),
            409,
            "CLIENT_COMMAND_CONFLICT",
        ),
    ],
)
def test_errors_are_bounded(client, error, status_code, code):
    http, service, _ = client
    service.error = error
    response = http.post(
        COMMANDS,
        headers=auth(),
        json={"client_request_id": "req_test", "text": "pare"},
    )
    assert response.status_code == status_code
    assert response.json() == {"code": code}


def test_voice_upload_is_raw_audio_with_session_authority(client):
    http, service, session = client

    response = http.post(
        VOICE,
        headers={
            **auth(),
            "X-Client-Request-Id": "voice_req_1",
            "Content-Type": "audio/mp4",
        },
        content=b"synthetic-mp4-bytes",
    )

    assert response.status_code == 200
    assert response.json()["modality"] == "VOICE"
    assert response.json()["input_text"] == "pare"
    assert service.calls[-1][0] == "voice"
    assert service.calls[-1][1] is session
    assert service.calls[-1][2]["client_request_id"] == "voice_req_1"
    assert service.calls[-1][2]["audio"] == b"synthetic-mp4-bytes"
    assert service.calls[-1][2]["mime_type"] == "audio/mp4"


def test_voice_requires_bounded_request_id_header(client):
    http, service, _ = client

    response = http.post(
        VOICE,
        headers={
            **auth(),
            "Content-Type": "audio/mp4",
        },
        content=b"audio",
    )

    assert response.status_code == 422
    assert not any(call[0] == "voice" for call in service.calls)


def test_dictation_wire_returns_text_only(client):
    http, service, _ = client
    response = http.post(
        "/api/v1/client/commands/transcribe",
        headers={**auth(), "Content-Type": "audio/mp4", "X-Client-Request-Id": "draft-test"},
        content=b"synthetic-mp4",
    )
    assert response.status_code == 200
    assert response.json() == {
        "contract_version": "1", "client_request_id": "draft-test", "transcript": "pare",
    }
    assert [call[0] for call in service.calls] == ["dictation"]
