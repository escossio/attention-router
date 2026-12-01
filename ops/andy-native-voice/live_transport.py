"""OpenAI Live transport, not an authority or a persistence engine.

Native clients authenticate with their existing ClientSession. All command effects
use the existing HTTPS Client API, including its admission/authority checks.
This candidate is not exposed by the public comparison laboratory.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

API_ORIGIN = "https://api.escossio.com"
LIVE_URL = "wss://api.openai.com/v1/live/sessions"
TOKEN = re.compile(r"cst_[A-Za-z0-9_-]{43}")
LIMIT = 240
MAX_AUDIO_BYTES = 48000 * LIMIT
PROMPT = (
    "Você é a interface vocal da Andy. Converse em português brasileiro, com naturalidade. "
    "Para uma solicitação de controle, consulta contextual, ou operação sobre o mundo do "
    "proprietário, delegue ao backend. Não simule a execução, não invente dados nem confirme "
    "mudanças antes do resultado verificado. O usuário verá o texto reconhecido para "
    "confirmar comandos operacionais. Uma interrupção da sua fala não significa pausar "
    "respostas do WhatsApp. Em caso de dúvida, esclareça. Somente o backend define "
    "o resultado, os estados e a autoridade. Converse normalmente quando não houver tarefa."
)


class BridgeError(RuntimeError):
    pass


@dataclass(frozen=True)
class Binding:
    human: str
    tenant: str
    device: str
    expires_at: datetime


class CommandApi:
    """Fixed origin, bounded responses, no redirects or automatic retries."""
    def __init__(self, http: ClientSession):
        self.http = http

    async def request(self, method, path, token, payload=None):
        if path not in ("/api/v1/client/bootstrap", "/api/v1/client/commands"):
            raise BridgeError("PATH_NOT_ALLOWED")
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise BridgeError("SESSION_INVALID")
        async with self.http.request(
            method, API_ORIGIN + path,
            headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
            json=payload, allow_redirects=False,
            timeout=ClientTimeout(total=50 if method == "POST" else 10),
        ) as response:
            if response.status != 200:
                raise BridgeError("CLIENT_API_HTTP_" + str(response.status))
            try:
                raw = await response.content.readexactly(65537)
            except asyncio.IncompleteReadError as exc:
                raw = exc.partial
            if len(raw) > 65536:
                raise BridgeError("RESPONSE_TOO_LARGE")
            try:
                value = json.loads(raw)
            except (ValueError, TypeError):
                raise BridgeError("RESPONSE_INVALID") from None
            if not isinstance(value, dict):
                raise BridgeError("RESPONSE_INVALID")
            return value

    async def verify(self, token):
        value = await self.request("GET", "/api/v1/client/bootstrap", token)
        try:
            tenant = value["active_tenant_id"]
            human = value["human_identity_id"]
            device = value["device"]
            expires = datetime.fromisoformat(value["session_expires_at"].replace("Z", "+00:00"))
            owners = [
                x for x in value["memberships"]
                if x["tenant_id"] == tenant and x["role"] == "OWNER" and x["status"] == "ACTIVE"
            ]
            if (
                value["contract_version"] != "1" or len(owners) != 1
                or device["status"] != "ACTIVE" or expires.tzinfo is None
                or expires <= datetime.now(timezone.utc)
                or not all(isinstance(x, str) and 0 < len(x) <= 128
                           for x in (human, tenant, device["device_id"]))
            ):
                raise BridgeError("AUTHORITY_REJECTED")
            return Binding(human, tenant, device["device_id"], expires)
        except (KeyError, TypeError, ValueError, AttributeError):
            raise BridgeError("BOOTSTRAP_INVALID") from None

    async def submit(self, token, expected, request_id, text):
        if await self.verify(token) != expected:
            raise BridgeError("SESSION_CHANGED")
        result = await self.request("POST", "/api/v1/client/commands", token, {
            "client_request_id": request_id, "text": text,
        })
        if (
            result.get("client_request_id") != request_id
            or result.get("input_text") != text
            or result.get("modality") != "TEXT"
            or result.get("state") not in {
                "RECEIVED", "COMPLETED", "CLARIFICATION_REQUIRED", "GENERAL_TASK_PENDING", "FAILED"
            }
            or not isinstance(result.get("command_id"), str)
        ):
            raise BridgeError("COMMAND_RESULT_UNCERTAIN")
        # Do not disclose the result after the bound session was revoked.
        if await self.verify(token) != expected:
            raise BridgeError("RESULT_SCOPE_CHANGED")
        response = result.get("response_text")
        if response is not None and (not isinstance(response, str) or len(response) > 4000):
            raise BridgeError("COMMAND_RESULT_INVALID")
        return {
            "command_id": result["command_id"],
            "client_request_id": request_id,
            "state": result["state"],
            "response_text": response,
        }


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    delegation_id: str | None
    text: str
    request_id: str


class Delegations:
    """Only input transcript fragments may propose a command; none can execute it.

    Every revision changes the proposal identity. Exact user confirmation and
    current server authority are needed. Do not reuse a delegation after execution.
    """
    def __init__(self, session_nonce):
        self.nonce = session_nonce
        self.fragments = []
        self.seen_events = set()
        self.seen_delegations = set()
        self.pending = None
        self.delegation = None
        self.consumed_end = -1
        self.manual_request_id = None

    def feed(self, event):
        kind = event.get("type")
        if kind not in ("session.input_transcript.delta", "session.delegation.created"):
            return None
        event_id = event.get("event_id")
        if not isinstance(event_id, str) or not 0 < len(event_id) <= 512:
            raise BridgeError("EVENT_INVALID")
        if event_id in self.seen_events:
            return None
        if len(self.seen_events) >= 2048:
            raise BridgeError("EVENT_LIMIT")
        self.seen_events.add(event_id)
        if kind == "session.input_transcript.delta":
            delta = event.get("delta")
            start, end = event.get("start_ms"), event.get("end_ms")
            if not isinstance(delta, str) or len(delta) > 4000 or not (
                type(start) is int and type(end) is int and 0 <= start <= end <= LIMIT * 1000 + 10000
            ):
                raise BridgeError("TRANSCRIPT_INVALID")
            if end <= self.consumed_end:
                return None
            if self.fragments and start > self.fragments[-1][1] + 1800:
                self.fragments.clear()
                self.pending = None
                self.delegation = None
            # A new fragment invalidates the precise text previously offered
            # through the explicit client action.
            if self.manual_request_id is not None:
                self.manual_request_id = None
                self.pending = None
            self.fragments.append((start, end, delta))
            if sum(len(x[2]) for x in self.fragments) > 4000:
                self.fragments.clear()
                self.pending = self.delegation = None
                return {"type": "proposal_cleared", "reason": "TRANSCRIPT_TOO_LONG"}
        else:
            item = event.get("delegation") or {}
            did = item.get("id")
            offset = event.get("offset_ms")
            if item.get("target") != "client" or not isinstance(did, str) or not (
                0 < len(did) <= 256 and type(offset) is int and 0 <= offset <= LIMIT * 1000 + 10000
            ):
                raise BridgeError("DELEGATION_INVALID")
            if did in self.seen_delegations:
                return None
            self.seen_delegations.add(did)
            self.pending = None
            self.manual_request_id = None
            self.delegation = (did, offset)

        if not self.delegation or not self.fragments:
            return {"type": "proposal_cleared"} if kind == "session.input_transcript.delta" else None
        did, offset = self.delegation
        # A delegation can precede the last transcript fragments. Reject unrelated
        # later utterances; present any revised text for fresh confirmation.
        if abs(self.fragments[-1][1] - offset) > 5000:
            self.pending = self.delegation = None
            return {"type": "proposal_cleared"}
        text = "".join(x[2] for x in self.fragments).strip()
        if not text:
            return None
        req = "live_" + hashlib.sha256((self.nonce + ":" + did).encode()).hexdigest()
        self.pending = Proposal(uuid.uuid4().hex, did, text, req)
        return {
            "type": "command_proposal", "proposal_id": self.pending.proposal_id,
            "text": text, "requires_confirmation": True,
        }

    def prepare_latest(self):
        """Explicit client action; a provider delegation event is not required."""
        text = "".join(x[2] for x in self.fragments).strip()
        if not text:
            raise BridgeError("NO_TRANSCRIPT")
        if self.pending is not None:
            return {
                "type": "command_proposal", "proposal_id": self.pending.proposal_id,
                "text": self.pending.text, "requires_confirmation": True,
            }
        self.manual_request_id = "live_" + uuid.uuid4().hex
        self.pending = Proposal(uuid.uuid4().hex, None, text, self.manual_request_id)
        return {
            "type": "command_proposal", "proposal_id": self.pending.proposal_id,
            "text": text, "requires_confirmation": True,
        }

    def take(self, proposal_id):
        proposal = self.pending
        if proposal is None or proposal_id != proposal.proposal_id:
            raise BridgeError("PROPOSAL_STALE")
        # Consume before external I/O. No automatic replay after an uncertain result.
        self.pending = self.delegation = None
        self.manual_request_id = None
        self.consumed_end = max(self.consumed_end, max(x[1] for x in self.fragments))
        self.fragments.clear()
        return proposal

    def discard(self):
        if self.fragments:
            self.consumed_end = max(self.consumed_end, max(x[1] for x in self.fragments))
        self.fragments.clear()
        self.pending = self.delegation = None
        self.manual_request_id = None


def commentary(proposal, result):
    text = result.get("response_text") or ""
    # The original API result is shown separately to the owner; Live can paraphrase.
    return {
        "type": "session.commentary.append",
        "event_id": "result_" + proposal.request_id,
        "delegation_id": proposal.delegation_id,
        "content": (
            "Resultado verificado da API Andy. Estado: " + result["state"] + ". "
            + ("Mensagem do backend: " + text[:1000] if text else "Sem mensagem de resposta.")
            + " Não afirme execução se o estado não confirmar COMPLETED."
        ),
    }


@asynccontextmanager
async def open_live(http, key):
    ws = await http.ws_connect(
        LIVE_URL, headers={"Authorization": "Bearer " + key},
        heartbeat=20, max_msg_size=2 * 1024 * 1024,
    )
    try:
        await ws.send_json({"type": "session.start", "session": {
            "model": "gpt-live-1.1", "instructions": PROMPT,
            "audio": {"format": {"type": "audio/pcm", "rate": 24000}, "output": {"voice": "marin"}},
            "delegation": {"type": "client", "acknowledgement_delay_ms": 800},
        }})
        async with asyncio.timeout(20):
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    raise BridgeError("LIVE_START_FAILED")
                event = json.loads(msg.data)
                if event.get("type") == "error":
                    raise BridgeError("LIVE_START_REFUSED")
                if event.get("type") == "session.started":
                    break
            else:
                raise BridgeError("LIVE_START_CLOSED")
        yield ws
    finally:
        if not ws.closed:
            try:
                await ws.send_json({"type": "session.close"})
                async with asyncio.timeout(4):
                    async for msg in ws:
                        if msg.type == WSMsgType.TEXT and json.loads(msg.data).get("type") == "session.closed":
                            break
            except (Exception, asyncio.CancelledError):
                pass
            await ws.close()


def build_app(*, api_key, api_factory=CommandApi, live_factory=open_live, max_sessions=8):
    """Loopback candidate. Native bearer only. No comparison-code or cookie auth."""
    if not api_key:
        raise BridgeError("PROVIDER_NOT_CONFIGURED")
    app = web.Application(client_max_size=16384)
    active = False
    starts = 0

    async def live(request):
        nonlocal active, starts
        header = request.headers.get("Authorization", "")
        # Browser comparison credentials are deliberately not accepted.
        if not header.startswith("Bearer ") or not TOKEN.fullmatch(header[7:]):
            raise web.HTTPUnauthorized()
        if request.query_string or request.headers.get("Origin"):
            raise web.HTTPForbidden()
        if active or starts >= max_sessions:
            raise web.HTTPTooManyRequests()
        active = True
        token = header[7:]
        socket = web.WebSocketResponse(heartbeat=15, max_msg_size=16384)
        try:
            async with ClientSession(timeout=ClientTimeout(total=None, connect=15)) as http:
                api = api_factory(http)
                try:
                    binding = await api.verify(token)
                except Exception:
                    raise web.HTTPForbidden() from None
                if not socket.can_prepare(request).ok:
                    raise web.HTTPBadRequest()
                await socket.prepare(request)
                starts += 1
                d = Delegations(uuid.uuid4().hex)
                begin = time.monotonic()
                sent = 0
                command_task = None
                current = True
                async with live_factory(http, api_key) as upstream:
                    await socket.send_json({"type": "ready", "model": "gpt-live-1.1", "voice": "marin"})
                    async def execute(proposal):
                        try:
                            result = await api.submit(token, binding, proposal.request_id, proposal.text)
                            if current:
                                await socket.send_json({"type": "command_result", **result})
                                await upstream.send_json(commentary(proposal, result))
                        except Exception:
                            if current:
                                await socket.send_json({
                                    "type": "command_uncertain", "client_request_id": proposal.request_id,
                                    "text": "Resultado não confirmado. Consulte o histórico; não repita automaticamente.",
                                })
                                await upstream.send_json({
                                    "type": "session.commentary.append", "delegation_id": proposal.delegation_id,
                                    "content": "O backend não confirmou o resultado. Não diga que a operação foi executada.",
                                })
                    async def incoming():
                        nonlocal sent, command_task
                        async for msg in socket:
                            if msg.type == WSMsgType.BINARY:
                                audio = msg.data
                                if not 0 < len(audio) <= 16384 or len(audio) % 2:
                                    break
                                sent += len(audio)
                                if sent > MAX_AUDIO_BYTES or sent > 48000 * (time.monotonic() - begin + 2):
                                    break
                                await upstream.send_json({
                                    "type": "session.input_audio.append",
                                    "audio": base64.b64encode(audio).decode(),
                                })
                            elif msg.type == WSMsgType.TEXT:
                                try:
                                    control = json.loads(msg.data)
                                except ValueError:
                                    break
                                if not isinstance(control, dict):
                                    break
                                kind = control.get("type")
                                if kind == "stop":
                                    break
                                if kind == "discard":
                                    d.discard()
                                    await socket.send_json({"type": "proposal_cleared"})
                                elif kind == "prepare_command" and set(control) == {"type"}:
                                    try:
                                        await socket.send_json(d.prepare_latest())
                                    except BridgeError:
                                        await socket.send_json({"type": "notice", "text": "Ainda não há fala reconhecida para enviar."})
                                elif kind == "confirm" and set(control) == {"type", "proposal_id"}:
                                    if command_task is not None and not command_task.done():
                                        await socket.send_json({"type": "notice", "text": "Comando anterior em andamento."})
                                        continue
                                    try:
                                        proposal = d.take(control["proposal_id"])
                                    except BridgeError:
                                        await socket.send_json({"type": "notice", "text": "Proposta mudou. Confira o texto atual."})
                                        continue
                                    await socket.send_json({"type": "command_pending", "client_request_id": proposal.request_id})
                                    command_task = asyncio.create_task(execute(proposal))
                                else:
                                    break
                            else:
                                break
                    async def outgoing():
                        async for msg in upstream:
                            if msg.type != WSMsgType.TEXT:
                                break
                            e = json.loads(msg.data)
                            kind = e.get("type")
                            if kind == "error":
                                await socket.send_json({"type": "error", "text": "Erro do provedor Live."})
                                break
                            if kind == "session.output_audio.delta":
                                audio = base64.b64decode(e.get("delta", ""), validate=True)
                                if len(audio) > 512000 or len(audio) % 2:
                                    raise BridgeError("OUTPUT_INVALID")
                                if audio:
                                    await socket.send_bytes(audio)
                            elif kind in ("session.input_transcript.delta", "session.output_transcript.delta"):
                                if isinstance(e.get("delta"), str):
                                    await socket.send_json({
                                        "type": "transcript", "who": "Você" if kind.startswith("session.input") else "Andy",
                                        "text": e["delta"][:4000],
                                    })
                            elif kind == "session.output_audio.clear":
                                await socket.send_json({"type": "interrupt"})
                            proposal = d.feed(e)
                            if proposal:
                                await socket.send_json(proposal)
                            if kind == "session.delegation.created":
                                did = e["delegation"]["id"]
                                await upstream.send_json({
                                    "type": "session.thinking.append", "delegation_id": did,
                                    "content": "O proprietário precisa confirmar o texto operacional no aplicativo. Aguarde o resultado do backend.",
                                })
                    async def authority_watch():
                        while True:
                            await asyncio.sleep(10)
                            if await api.verify(token) != binding:
                                raise BridgeError("SESSION_CHANGED")
                    tasks = [asyncio.create_task(f()) for f in (incoming, outgoing, authority_watch)]
                    try:
                        # End at the original credential expiry, even if a periodic
                        # authority check has not yet observed it.
                        remaining = max(0, (binding.expires_at - datetime.now(timezone.utc)).total_seconds())
                        done, _ = await asyncio.wait(tasks, timeout=min(LIMIT, remaining), return_when=asyncio.FIRST_COMPLETED)
                        for task in done:
                            if not task.cancelled() and task.exception() is not None:
                                raise BridgeError("LIVE_SESSION_INTERRUPTED")
                    finally:
                        current = False
                        d.discard()
                        for t in tasks:
                            t.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
                        if command_task is not None:
                            # Do not cancel a submitted HTTP command or retry it on disconnect.
                            await asyncio.gather(command_task, return_exceptions=True)
        except web.HTTPException:
            raise
        except Exception:
            if socket.prepared and not socket.closed:
                await socket.send_json({"type": "error", "text": "Sessão Live indisponível."})
        finally:
            active = False
            if socket.prepared and not socket.closed:
                await socket.close()
        return socket

    app.router.add_get("/api/v1/client/live", live)
    return app
