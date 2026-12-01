import unittest
from datetime import datetime, timedelta, timezone
from aiohttp.test_utils import TestClient, TestServer
from live_transport import Delegations, CommandApi, BridgeError, Binding, build_app, commentary


class DelegationTests(unittest.TestCase):
    def test_partial_and_duplicate_cannot_execute(self):
        d = Delegations("synthetic")
        d.feed(
            {
                "type": "session.input_transcript.delta",
                "event_id": "u1",
                "delta": "Andy, aguarde ",
                "start_ms": 100,
                "end_ms": 700,
            }
        )
        a = d.feed(
            {
                "type": "session.delegation.created",
                "event_id": "d1",
                "offset_ms": 1000,
                "delegation": {"id": "del_1", "target": "client"},
            }
        )
        b = d.feed(
            {
                "type": "session.input_transcript.delta",
                "event_id": "u2",
                "delta": "15 minutos para responder.",
                "start_ms": 700,
                "end_ms": 1600,
            }
        )
        self.assertNotEqual(a["proposal_id"], b["proposal_id"])
        with self.assertRaises(BridgeError):
            d.take(a["proposal_id"])
        p = d.take(b["proposal_id"])
        self.assertEqual(p.text, "Andy, aguarde 15 minutos para responder.")
        with self.assertRaises(BridgeError):
            d.take(b["proposal_id"])
        self.assertIsNone(
            d.feed(
                {
                    "type": "session.delegation.created",
                    "event_id": "d2",
                    "offset_ms": 1600,
                    "delegation": {"id": "del_1", "target": "client"},
                }
            )
        )
        self.assertEqual(
            commentary(p, {"state": "CLARIFICATION_REQUIRED", "response_text": "Qual conversa?"})[
                "delegation_id"
            ],
            "del_1",
        )

    def test_explicit_prepare_without_provider_delegation(self):
        d = Delegations("synthetic")
        d.feed(
            {
                "type": "session.input_transcript.delta",
                "event_id": "u1",
                "delta": "pause",
                "start_ms": 100,
                "end_ms": 700,
            }
        )
        first = d.prepare_latest()
        d.feed(
            {
                "type": "session.input_transcript.delta",
                "event_id": "u2",
                "delta": " as respostas automáticas",
                "start_ms": 700,
                "end_ms": 1600,
            }
        )
        with self.assertRaises(BridgeError):
            d.take(first["proposal_id"])
        second = d.prepare_latest()
        p = d.take(second["proposal_id"])
        self.assertEqual(p.text, "pause as respostas automáticas")
        self.assertIsNone(p.delegation_id)
        self.assertIsNone(
            commentary(p, {"state": "COMPLETED", "response_text": "Andy pausada."})["delegation_id"]
        )
        with self.assertRaises(BridgeError):
            d.prepare_latest()

    def test_output_is_not_command_and_discard(self):
        d = Delegations("synthetic")
        self.assertIsNone(d.feed({"type": "session.output_transcript.delta", "delta": "pare"}))
        self.assertIsNone(
            d.feed(
                {
                    "type": "session.delegation.created",
                    "event_id": "d",
                    "offset_ms": 1000,
                    "delegation": {"id": "x", "target": "client"},
                }
            )
        )
        d.discard()
        with self.assertRaises(BridgeError):
            d.take("x")


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_http_path_and_revalidation(self):
        binding = Binding(
            "hid_synthetic",
            "tenant_synthetic",
            "cdev_synthetic",
            datetime.now(timezone.utc) + timedelta(minutes=5),
        )

        class Fake(CommandApi):
            def __init__(self):
                self.calls = []
                self.scopes = [binding, binding]

            async def verify(self, token):
                return self.scopes.pop(0)

            async def request(self, method, path, token, payload=None):
                self.calls.append((method, path, payload))
                return {
                    "command_id": "cmd_synthetic",
                    "client_request_id": payload["client_request_id"],
                    "input_text": payload["text"],
                    "modality": "TEXT",
                    "state": "COMPLETED",
                    "response_text": "Andy pausada.",
                }

        api = Fake()
        r = await api.submit("synthetic", binding, "live_test", "pare")
        self.assertEqual(r["state"], "COMPLETED")
        self.assertEqual(
            api.calls,
            [
                (
                    "POST",
                    "/api/v1/client/commands",
                    {"client_request_id": "live_test", "text": "pare"},
                )
            ],
        )
        api.scopes = [Binding("different", binding.tenant, binding.device, binding.expires_at)]
        with self.assertRaises(BridgeError):
            await api.submit("synthetic", binding, "live_test2", "pare")
        self.assertEqual(len(api.calls), 1)

    async def test_lab_code_and_cookie_never_authorize(self):
        async with TestClient(TestServer(build_app(api_key="synthetic"))) as client:
            for headers in (
                {},
                {"Authorization": "Bearer synthetic"},
                {"Cookie": "andy_voice_lab=synthetic"},
            ):
                r = await client.get("/api/v1/client/live", headers=headers)
                self.assertEqual(r.status, 401)
            r = await client.get(
                "/api/v1/client/live",
                headers={
                    "Authorization": "Bearer cst_" + "a" * 43,
                    "Origin": "https://audio.escossio.com",
                },
            )
            self.assertEqual(r.status, 403)


if __name__ == "__main__":
    unittest.main()
