"""Synthetic regressions for command evidence, stable review and honest results."""
import unittest
from live_transport import (
    BridgeError, Delegations, Proposal, PROMPT, commentary, selected_text,
    MAX_HISTORY_CHARS, control_commentary,
)


def speech(event_id, text, start, end):
    return {
        "type": "session.input_transcript.delta", "event_id": event_id,
        "delta": text, "start_ms": start, "end_ms": end,
    }


def delegate(event_id, delegation_id, offset):
    return {
        "type": "session.delegation.created", "event_id": event_id,
        "offset_ms": offset, "delegation": {"id": delegation_id, "target": "client"},
    }


def select(first, last=None):
    return {"decision": "selected", "first_fragment_id": first, "last_fragment_id": last or first}


class StableOperationalProposalTests(unittest.TestCase):
    def original(self):
        d = Delegations("synthetic-proposal")
        text = "Ajuste o intervalo das respostas para sete segundos."
        d.feed(speech("original", text, 100, 2000))
        self.assertIsNone(d.feed(delegate("delegated", "operation-1", 2000)))
        self.assertIsNone(d.proposal_event())
        proposal = d.apply_selection(d.selection_snapshot(), select("original"))
        self.assertEqual(proposal["text"], text)
        return d, proposal

    def test_navigation_after_long_pause_does_not_replace_operation(self):
        d, original = self.original()
        d.feed(speech("navigation", "Onde fica o controle de confirmação?", 5000, 6500))
        d.feed(delegate("meta-delegated", "navigation-2", 6500))
        current = d.proposal_event()
        self.assertEqual(current, original)
        with self.assertRaisesRegex(BridgeError, "PROPOSAL_RECHECK_REQUIRED"):
            d.take(current["proposal_id"])
        self.assertTrue(d.revalidate_confirmation(
            d.selection_snapshot(), select("original"), current["proposal_id"],
        ))
        self.assertEqual(d.take(current["proposal_id"]).text, original["text"])
        with self.assertRaises(BridgeError):
            d.take(current["proposal_id"])

    def test_navigation_with_short_pause_does_not_append_to_operation(self):
        d, original = self.original()
        d.feed(speech("navigation", " Apareceu uma opção na tela.", 2300, 3600))
        self.assertEqual(d.proposal_event(), original)

    def test_explicit_discard_allows_new_command_without_reusing_old_identity(self):
        d, original = self.original()
        d.discard()
        with self.assertRaises(BridgeError):
            d.take(original["proposal_id"])
        text = "Ajuste o intervalo para nove segundos."
        d.feed(speech("replacement", text, 7000, 9000))
        replacement = d.apply_selection(d.selection_snapshot(), select("replacement"))
        self.assertNotEqual(replacement["proposal_id"], original["proposal_id"])
        self.assertEqual(d.take(replacement["proposal_id"]).text, text)

    def test_new_input_invalidates_an_inflight_selection(self):
        d = Delegations("snapshot")
        d.feed(speech("prefix", "Ajuste o intervalo", 100, 500))
        snapshot = d.selection_snapshot()
        d.feed(speech("suffix", " para nove segundos.", 500, 1000))
        with self.assertRaisesRegex(BridgeError, "SELECTION_STALE"):
            d.apply_selection(snapshot, select("prefix"))
        self.assertIsNone(d.proposal_event())

    def test_discard_invalidates_snapshot_even_without_new_speech(self):
        d = Delegations("snapshot")
        d.feed(speech("original", "Pause as respostas.", 100, 1000))
        snapshot = d.selection_snapshot()
        d.discard()
        with self.assertRaisesRegex(BridgeError, "SELECTION_STALE"):
            d.apply_selection(snapshot, select("original"))

    def test_later_correction_cannot_execute_original(self):
        d, original = self.original()
        d.feed(speech("correction", "Ajuste o intervalo para nove segundos.", 5000, 7000))
        self.assertFalse(d.revalidate_confirmation(
            d.selection_snapshot(), select("correction"), original["proposal_id"],
        ))
        with self.assertRaisesRegex(BridgeError, "PROPOSAL_RECHECK_REQUIRED"):
            d.take(original["proposal_id"])

    def test_same_text_from_another_interval_is_not_the_confirmed_request(self):
        d, original = self.original()
        d.feed(speech("repeated", original["text"], 5000, 7000))
        self.assertFalse(d.revalidate_confirmation(
            d.selection_snapshot(), select("repeated"), original["proposal_id"],
        ))

    def test_new_input_during_confirmation_revalidation_is_stale(self):
        d, original = self.original()
        d.feed(speech("navigation", "Onde está o controle?", 5000, 6000))
        snapshot = d.selection_snapshot()
        d.feed(speech("correction", "Não execute esse pedido.", 7000, 8000))
        with self.assertRaisesRegex(BridgeError, "SELECTION_STALE"):
            d.revalidate_confirmation(snapshot, select("original"), original["proposal_id"])

    def test_backend_question_is_context_and_never_selectable_input(self):
        d = Delegations("clarification")
        d.note_result({"state": "CLARIFICATION_REQUIRED", "response_text": "Qual intervalo?"})
        d.feed(speech("answer", "Nove segundos.", 100, 1000))
        snapshot = d.selection_snapshot()
        self.assertEqual(snapshot.backend_question, "Qual intervalo?")
        self.assertEqual(selected_text(snapshot, select("answer")), "Nove segundos.")
        with self.assertRaises(BridgeError):
            selected_text(snapshot, select("backend_question"))
        d.note_result({"state": "GENERAL_TASK_PENDING", "response_text": "Mensagem genérica."})
        self.assertIsNone(d.selection_snapshot().backend_question)

    def test_history_limit_never_silently_drops_the_original_request(self):
        d = Delegations("bounded")
        for i in range(MAX_HISTORY_CHARS // 4000 + 1):
            d.feed(speech("part-" + str(i), "x" * 4000, i * 1000, i * 1000 + 500))
        self.assertLessEqual(sum(len(x.text) for x in d.fragments), MAX_HISTORY_CHARS)
        with self.assertRaisesRegex(BridgeError, "SELECTION_HISTORY_FULL"):
            d.selection_snapshot()


class LiteralSelectionTests(unittest.TestCase):
    def setUp(self):
        d = Delegations("literal")
        for i, text in enumerate(("Não ", "mude ", "o intervalo.")):
            d.feed(speech("part-" + str(i), text, i * 100, (i + 1) * 100))
        self.snapshot = d.selection_snapshot()

    def test_the_whole_contiguous_interval_is_preserved(self):
        self.assertEqual(
            selected_text(self.snapshot, select("part-0", "part-2")),
            "Não mude o intervalo.",
        )

    def test_unknown_reversed_extra_and_non_selected_ranges_are_rejected(self):
        invalid = (
            select("invented"), select("part-2", "part-0"),
            {**select("part-0"), "text": "Mude para 99 segundos."},
            {"decision": "no_request", "first_fragment_id": "part-0", "last_fragment_id": None},
            {"decision": [], "first_fragment_id": None, "last_fragment_id": None},
        )
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(BridgeError):
                selected_text(self.snapshot, item)

    def test_non_selected_decision_has_no_command(self):
        for decision in ("no_request", "needs_clarification"):
            self.assertIsNone(selected_text(self.snapshot, {
                "decision": decision, "first_fragment_id": None, "last_fragment_id": None,
            }))


class TruthfulResultTests(unittest.TestCase):
    def test_general_pending_does_not_repeat_unsupported_backend_promise(self):
        proposal = Proposal("proposal", "delegation", "Pedido sintético.", "request")
        message = commentary(proposal, {
            "state": "GENERAL_TASK_PENDING",
            "response_text": "O fluxo geral executará a tarefa mais tarde.",
        })["content"]
        self.assertIn("GENERAL_TASK_PENDING", message)
        self.assertIn("não iniciou execução", message)
        self.assertIn("não há acompanhamento", message)
        self.assertNotIn("O fluxo geral executará a tarefa mais tarde.", message)

    def test_live_knows_the_actual_controls_without_claiming_a_click(self):
        for label in ("Preparar comando com minha fala", "Confirmar comando", "Descartar"):
            self.assertIn(label, PROMPT)
        self.assertIn("não prometa consultar", PROMPT)

    def test_confirmation_check_reports_the_received_click_without_claiming_execution(self):
        import json
        d = Delegations("controls")
        d.feed(speech("original", "Pause as respostas.", 100, 1000))
        d.apply_selection(d.selection_snapshot(), select("original"))
        facts = json.loads(control_commentary(d, "confirmation_check")["content"])
        self.assertEqual(facts["state"], "confirmation_check")
        self.assertIn("confirmação explícita foi recebida", facts["guidance"])
        self.assertIn("Nenhum comando foi enviado ainda", facts["guidance"])


if __name__ == "__main__":
    unittest.main()
