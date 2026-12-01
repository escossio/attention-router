"""Responses wire-contract tests with a local in-memory HTTP boundary."""
import asyncio
import json
import unittest
from live_transport import (
    BridgeError, SelectionSnapshot, TranscriptFragment, TranscriptSelector,
    SELECTOR_TIMEOUT, SELECTION_INSTRUCTIONS,
)


class Body:
    def __init__(self, raw):
        self.raw = raw
        self.read_sizes = []

    async def readexactly(self, count):
        self.read_sizes.append(count)
        if len(self.raw) < count:
            raise asyncio.IncompleteReadError(self.raw, count)
        return self.raw[:count]


class Response:
    def __init__(self, payload, status=200, raw=None):
        self.status = status
        self.content = Body(raw if raw is not None else json.dumps(payload).encode())

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class Http:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def completed(value):
    return {
        "status": "completed",
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "role": "assistant", "content": [
                {"type": "output_text", "text": json.dumps(value)},
            ]},
        ],
    }


class SelectorWireTests(unittest.IsolatedAsyncioTestCase):
    def snapshot(self):
        return SelectionSnapshot(
            7, (TranscriptFragment("first", "Pause as respostas."),),
            "Pergunta factual do backend.", "delegation",
        )

    async def test_request_has_no_tools_storage_redirects_or_free_command_output(self):
        value = {"decision": "selected", "first_fragment_id": "first", "last_fragment_id": "first"}
        response = Response(completed(value))
        http = Http(response)
        result = await TranscriptSelector(http, "synthetic-key").select(self.snapshot())
        self.assertEqual(result, value)
        self.assertEqual(len(http.calls), 1)
        url, options = http.calls[0]
        self.assertEqual(url, "https://api.openai.com/v1/responses")
        self.assertFalse(options["allow_redirects"])
        self.assertEqual(options["timeout"].total, SELECTOR_TIMEOUT)
        payload = options["json"]
        self.assertEqual(payload["model"], "gpt-5.6-sol")
        self.assertFalse(payload["store"])
        self.assertNotIn("tools", payload)
        self.assertNotIn("previous_response_id", payload)
        source = json.loads(payload["input"])
        self.assertEqual(source["input_fragments"], [{"id": "first", "text": "Pause as respostas."}])
        self.assertEqual(source["backend_question"], "Pergunta factual do backend.")
        schema = payload["text"]["format"]
        self.assertEqual(schema["type"], "json_schema")
        self.assertTrue(schema["strict"])
        self.assertFalse(schema["schema"]["additionalProperties"])
        self.assertEqual(set(schema["schema"]["properties"]), {
            "decision", "first_fragment_id", "last_fragment_id",
        })
        self.assertEqual(response.content.read_sizes, [65537])

    async def test_http_error_is_not_retried(self):
        http = Http(Response({}, status=429))
        with self.assertRaisesRegex(BridgeError, "SELECTOR_HTTP_429"):
            await TranscriptSelector(http, "synthetic-key").select(self.snapshot())
        self.assertEqual(len(http.calls), 1)
        self.assertEqual(http.response.content.read_sizes, [])

    async def test_refusal_incomplete_tool_call_and_fabricated_reference_are_rejected(self):
        cases = (
            {"status": "incomplete", "output": []},
            {"status": "completed", "output": [
                {"type": "message", "role": "assistant", "content": [
                    {"type": "refusal", "refusal": "Synthetic refusal"},
                ]},
            ]},
            {"status": "completed", "output": [{"type": "function_call", "name": "execute"}]},
            completed({"decision": "selected", "first_fragment_id": "invented", "last_fragment_id": "invented"}),
            completed({"decision": "selected", "first_fragment_id": "first", "last_fragment_id": "first", "text": "invented"}),
        )
        for value in cases:
            with self.subTest(value=value), self.assertRaises(BridgeError):
                await TranscriptSelector(Http(Response(value)), "synthetic-key").select(self.snapshot())

    async def test_oversized_body_is_rejected_without_unbounded_read(self):
        response = Response({}, raw=b"x" * 70000)
        with self.assertRaisesRegex(BridgeError, "SELECTOR_RESPONSE_TOO_LARGE"):
            await TranscriptSelector(Http(response), "synthetic-key").select(self.snapshot())
        self.assertEqual(response.content.read_sizes, [65537])

    async def test_operational_ambiguity_is_explicitly_left_for_existing_backend(self):
        self.assertIn("select a complete spoken request even if it has multiple operational interpretations", SELECTION_INSTRUCTIONS)
        self.assertIn("the existing backend must clarify those meanings", SELECTION_INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
