"""Loopback WS tests; API, provider, and semantic selector are synthetic.

No external network, database, credentials, or service shutdown is exercised.
"""
from __future__ import annotations
import asyncio
import base64
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer
import live_transport as transport
from test_live_semantics import speech, delegate, select

TOKEN = "cst_" + "a" * 43
DEADLINE = 3


class SyntheticUpstream:
    def __init__(self):
        self.events = asyncio.Queue()
        self.received = asyncio.Queue()

    async def emit(self, event):
        await self.events.put(SimpleNamespace(type=WSMsgType.TEXT, data=json.dumps(event)))

    async def send_json(self, event):
        await self.received.put(json.loads(json.dumps(event)))

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.events.get()

    @asynccontextmanager
    async def connect(self, http, key):
        assert key == "synthetic-no-provider-credential"
        yield self


class SyntheticCommandApi:
    def __init__(self):
        self.binding = transport.Binding(
            "hid_synthetic", "tenant_synthetic", "cdev_synthetic",
            datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        self.submissions = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.state = "COMPLETED"
        self.response = "Consulta sintética concluída."
        self.error = None

    async def verify(self, token):
        if token != TOKEN:
            raise transport.BridgeError("SYNTHETIC_AUTHORITY_REJECTED")
        return self.binding

    async def submit(self, token, expected, request_id, text):
        assert token == TOKEN and expected == self.binding
        self.submissions.append((request_id, text))
        self.entered.set()
        await self.release.wait()
        if self.error is not None:
            raise self.error
        return {
            "command_id": "cmd_synthetic", "client_request_id": request_id,
            "state": self.state, "response_text": self.response,
        }


class SelectionPlan:
    def __init__(self, result, *, blocked=False, ignore_cancel=False):
        self.result = result
        self.gate = asyncio.Event()
        if not blocked:
            self.gate.set()
        self.entered = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.finished = asyncio.Event()
        self.ignore_cancel = ignore_cancel


class SyntheticSelector:
    def __init__(self):
        self.plans = []
        self.snapshots = []

    async def select(self, snapshot):
        self.snapshots.append(snapshot)
        if not self.plans:
            raise AssertionError("Unexpected semantic request")
        plan = self.plans.pop(0)
        plan.entered.set()
        try:
            try:
                await plan.gate.wait()
            except asyncio.CancelledError:
                plan.cancelled.set()
                if not plan.ignore_cancel:
                    raise
                await plan.gate.wait()
            if isinstance(plan.result, Exception):
                raise plan.result
            return plan.result
        finally:
            plan.finished.set()


class NativeLiveTransportIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.api = SyntheticCommandApi()
        self.upstream = SyntheticUpstream()
        self.selector = SyntheticSelector()
        self.all_plans = []
        self.events = []
        app = transport.build_app(
            api_key="synthetic-no-provider-credential",
            api_factory=lambda http: self.api,
            live_factory=self.upstream.connect,
            selector_factory=lambda http, key: self.selector,
        )
        self.client = TestClient(TestServer(app, host="127.0.0.1"))
        await self.client.start_server()
        self.ws = await self.client.ws_connect(
            "/api/v1/client/live", headers={"Authorization": "Bearer " + TOKEN},
            max_msg_size=1024 * 1024,
        )
        ready = await self.next_json("ready")
        self.assertEqual((ready["model"], ready["voice"]), ("gpt-live-1.1", "marin"))

    async def asyncTearDown(self):
        self.api.release.set()
        for plan in self.all_plans:
            plan.gate.set()
        if self.ws is not None and not self.ws.closed:
            await asyncio.wait_for(self.ws.close(), DEADLINE)
        await asyncio.wait_for(self.client.close(), DEADLINE)

    def plan(self, result, **kwargs):
        plan = SelectionPlan(result, **kwargs)
        self.selector.plans.append(plan)
        self.all_plans.append(plan)
        return plan

    async def next_json(self, kind):
        async with asyncio.timeout(DEADLINE):
            for _ in range(32):
                msg = await self.ws.receive()
                self.assertEqual(msg.type, WSMsgType.TEXT, repr(msg))
                event = json.loads(msg.data)
                self.events.append(event)
                self.assertNotEqual(event.get("type"), "error", event)
                if event.get("type") == kind:
                    return event
            self.fail("Missing event " + kind)

    async def next_upstream(self, kind):
        async with asyncio.timeout(DEADLINE):
            for _ in range(32):
                event = await self.upstream.received.get()
                if event.get("type") == kind:
                    return event
            self.fail("Missing upstream event " + kind)

    async def input(self, event_id, text, start, end):
        await self.upstream.emit(speech(event_id, text, start, end))
        transcript = await self.next_json("transcript")
        self.assertEqual(transcript["text"], text)
        # A provider event after the input acts as an ordered processing barrier only.
        await self.upstream.emit(delegate("event-" + event_id, "delegation-" + event_id, end))
        await self.next_upstream("session.thinking.append")

    async def prepare(self, result):
        plan = self.plan(result)
        await self.ws.send_json({"type": "prepare_command"})
        await asyncio.wait_for(plan.entered.wait(), DEADLINE)
        proposal = await self.next_json("command_proposal")
        self.assertTrue(proposal["requires_confirmation"])
        return proposal

    async def original(self):
        text = "Pause as respostas automáticas."
        await self.input("original", text, 100, 1800)
        self.assertEqual(self.api.submissions, [])
        self.assertEqual(self.selector.snapshots, [])
        proposal = await self.prepare(select("original"))
        self.assertEqual(proposal["text"], text)
        return proposal

    async def finish_command(self, proposal):
        pending = await self.next_json("command_pending")
        await asyncio.wait_for(self.api.entered.wait(), DEADLINE)
        self.assertEqual(self.api.submissions, [(pending["client_request_id"], proposal["text"])])
        self.api.release.set()
        result = await self.next_json("command_result")
        self.assertEqual(result["client_request_id"], pending["client_request_id"])
        return result

    async def test_authenticated_audio_roundtrip_and_interrupt(self):
        microphone_pcm = b"\x01\x00\xff\x7f" * 160
        await self.ws.send_bytes(microphone_pcm)
        appended = await self.next_upstream("session.input_audio.append")
        self.assertEqual(base64.b64decode(appended["audio"], validate=True), microphone_pcm)
        speaker_pcm = b"\x02\x00\xfe\xff" * 120
        await self.upstream.emit({
            "type": "session.output_audio.delta", "delta": base64.b64encode(speaker_pcm).decode(),
        })
        audio = await asyncio.wait_for(self.ws.receive(), DEADLINE)
        self.assertEqual((audio.type, audio.data), (WSMsgType.BINARY, speaker_pcm))
        await self.upstream.emit({"type": "session.output_audio.clear"})
        self.assertEqual(await self.next_json("interrupt"), {"type": "interrupt"})
        self.assertEqual(self.api.submissions, [])

    async def test_prepare_selects_original_before_navigation_and_confirmation_executes_once(self):
        text = "Pause as respostas automáticas."
        await self.input("original", text, 100, 1800)
        await self.input("navigation", "Onde está a confirmação?", 5000, 6500)
        proposal = await self.prepare(select("original"))
        self.assertEqual(proposal["text"], text)
        self.assertEqual(len(self.selector.snapshots), 1)
        self.assertEqual(len(self.selector.snapshots[0].fragments), 2)
        self.assertEqual(self.api.submissions, [])
        await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
        pending = await self.next_json("command_pending")
        await asyncio.wait_for(self.api.entered.wait(), DEADLINE)
        await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
        await self.next_json("notice")
        self.assertEqual(self.api.submissions, [(pending["client_request_id"], text)])
        self.api.release.set()
        await self.next_json("command_result")
        await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
        await self.next_json("notice")
        self.assertEqual(len(self.api.submissions), 1)
        self.assertEqual(len(self.selector.snapshots), 1)

    async def test_audio_flows_while_selection_waits_and_new_input_invalidates_result(self):
        await self.input("prefix", "Ajuste o intervalo", 100, 700)
        plan = self.plan(select("prefix"), blocked=True)
        await self.ws.send_json({"type": "prepare_command"})
        await asyncio.wait_for(plan.entered.wait(), DEADLINE)
        await self.next_json("notice")
        pcm = b"\x03\x00" * 160
        await self.ws.send_bytes(pcm)
        audio = await self.next_upstream("session.input_audio.append")
        self.assertEqual(base64.b64decode(audio["audio"]), pcm)
        await self.upstream.emit({
            "type": "session.output_audio.delta", "delta": base64.b64encode(pcm).decode(),
        })
        returned = await self.ws.receive()
        self.assertEqual((returned.type, returned.data), (WSMsgType.BINARY, pcm))
        await self.upstream.emit({"type": "session.output_audio.clear"})
        await self.next_json("interrupt")
        await self.input("suffix", " para nove segundos.", 700, 1700)
        plan.gate.set()
        notice = await self.next_json("notice")
        self.assertIn("Chegou nova fala", notice["text"])
        self.assertFalse(any(e["type"] == "command_proposal" for e in self.events))
        self.assertEqual(self.api.submissions, [])

    async def test_discard_blocks_late_selector_callback_even_if_it_ignores_cancellation(self):
        await self.input("original", "Pause as respostas.", 100, 1000)
        plan = self.plan(select("original"), blocked=True, ignore_cancel=True)
        await self.ws.send_json({"type": "prepare_command"})
        await asyncio.wait_for(plan.entered.wait(), DEADLINE)
        await self.ws.send_json({"type": "discard"})
        await self.next_json("proposal_cleared")
        await asyncio.wait_for(plan.cancelled.wait(), DEADLINE)
        plan.gate.set()
        await asyncio.wait_for(plan.finished.wait(), DEADLINE)
        await self.input("fresh", "Consulte o estado atual.", 5000, 6500)
        self.assertFalse(any(e["type"] == "command_proposal" for e in self.events))
        self.assertEqual(self.api.submissions, [])
        self.assertEqual(len(self.selector.snapshots), 1)

    async def test_stop_blocks_late_selector_callback(self):
        await self.input("original", "Pause as respostas.", 100, 1000)
        plan = self.plan(select("original"), blocked=True, ignore_cancel=True)
        await self.ws.send_json({"type": "prepare_command"})
        await asyncio.wait_for(plan.entered.wait(), DEADLINE)
        await self.next_json("notice")
        await self.ws.send_json({"type": "stop"})
        await asyncio.wait_for(plan.cancelled.wait(), DEADLINE)
        plan.gate.set()
        await asyncio.wait_for(plan.finished.wait(), DEADLINE)
        closed = await asyncio.wait_for(self.ws.receive(), DEADLINE)
        self.assertIn(closed.type, (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED))
        self.assertEqual(self.api.submissions, [])

    async def test_confirmation_after_navigation_revalidates_without_releasing_sdk_flag(self):
        proposal = await self.original()
        await self.input("navigation", "A opção está visível.", 5000, 6000)
        plan = self.plan(select("original"), blocked=True)
        start = len(self.events)
        await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
        await asyncio.wait_for(plan.entered.wait(), DEADLINE)
        pcm = b"\x01\x00" * 160
        await self.ws.send_bytes(pcm)
        self.assertEqual(base64.b64decode((await self.next_upstream("session.input_audio.append"))["audio"]), pcm)
        self.assertEqual(self.api.submissions, [])
        plan.gate.set()
        await self.finish_command(proposal)
        self.assertFalse(any(e["type"] == "notice" for e in self.events[start:]))
        self.assertEqual(len(self.selector.snapshots), 2)

    async def test_later_correction_rejects_old_confirmation_without_post(self):
        proposal = await self.original()
        await self.input("corrected", "Ative as respostas automáticas.", 5000, 7000)
        self.plan(select("corrected"))
        await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
        await self.next_json("proposal_cleared")
        notice = await self.next_json("notice")
        self.assertIn("Nada foi enviado", notice["text"])
        self.assertEqual(self.api.submissions, [])

    async def test_same_text_in_another_interval_rejects_old_confirmation(self):
        proposal = await self.original()
        await self.input("repeat", proposal["text"], 5000, 7000)
        self.plan(select("repeat"))
        await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
        await self.next_json("proposal_cleared")
        await self.next_json("notice")
        self.assertEqual(self.api.submissions, [])

    async def test_new_input_during_confirmation_revalidation_prevents_post(self):
        proposal = await self.original()
        await self.input("navigation", "Onde está o controle?", 5000, 6000)
        plan = self.plan(select("original"), blocked=True)
        await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
        await asyncio.wait_for(plan.entered.wait(), DEADLINE)
        await self.input("cancel", "Não execute esse pedido.", 7000, 8000)
        plan.gate.set()
        await self.next_json("proposal_cleared")
        self.assertIn("Chegou nova fala", (await self.next_json("notice"))["text"])
        self.assertEqual(self.api.submissions, [])

    async def test_confirmation_timeout_clears_proposal_without_post(self):
        proposal = await self.original()
        await self.input("navigation", "A opção está visível.", 5000, 6000)
        plan = self.plan(select("original"), blocked=True)
        with patch.object(transport, "SELECTOR_TIMEOUT", 0.05):
            await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
            await asyncio.wait_for(plan.entered.wait(), DEADLINE)
            await self.next_json("proposal_cleared")
            await self.next_json("notice")
        self.assertEqual(self.api.submissions, [])

    async def test_accepted_confirmation_survives_receipt_backpressure_and_discard(self):
        proposal = await self.original()
        await self.input("navigation", "A opção está visível.", 5000, 6000)
        self.plan(select("original"))
        blocked = asyncio.Event()
        never = asyncio.Event()
        original_send = web.WebSocketResponse.send_json

        async def delayed_send(server, event, *args, **kwargs):
            if event.get("type") == "command_pending":
                blocked.set()
                await never.wait()
            return await original_send(server, event, *args, **kwargs)

        with patch.object(web.WebSocketResponse, "send_json", delayed_send), patch.object(
            transport, "CONTROL_DELIVERY_TIMEOUT", 0.05,
        ):
            await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
            await asyncio.wait_for(blocked.wait(), DEADLINE)
            await self.ws.send_json({"type": "discard"})
            await self.next_json("proposal_cleared")
            await asyncio.wait_for(self.api.entered.wait(), DEADLINE)
            self.assertEqual(len(self.api.submissions), 1)
            self.assertEqual(self.api.submissions[0][1], proposal["text"])
            self.api.release.set()
            await self.next_json("command_result")
        self.assertFalse(any("Nada foi enviado" in e.get("text", "") for e in self.events))

    async def test_general_pending_is_reported_without_background_execution_promise(self):
        self.api.state = "GENERAL_TASK_PENDING"
        self.api.response = "O fluxo geral executará a tarefa mais tarde."
        proposal = await self.original()
        await self.ws.send_json({"type": "confirm", "proposal_id": proposal["proposal_id"]})
        result = await self.finish_command(proposal)
        self.assertEqual(result["state"], "GENERAL_TASK_PENDING")
        async with asyncio.timeout(DEADLINE):
            while True:
                event = await self.next_upstream("session.commentary.append")
                if event.get("event_id", "").startswith("result_"):
                    break
        self.assertIn("não iniciou execução", event["content"])
        self.assertIn("não há acompanhamento", event["content"])
        self.assertNotIn(self.api.response, event["content"])
        self.assertEqual(len(self.api.submissions), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
