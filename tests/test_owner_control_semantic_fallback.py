from unittest.mock import Mock

import pytest

from attention_router.adapters.wwebjs_owner_control import (
    OwnerControlParseStatus,
    parse_owner_grace_control,
)
from attention_router.application import owner_control_semantic
from attention_router.application.client_command import ClientCommandService
from attention_router.application.client_session import ClientSessionService
from attention_router.application.owner_control import GraceSecondsParameters, OwnerControlAction
from attention_router.application.owner_control_semantic import OwnerControlSemanticOutput
from attention_router.config import settings


@pytest.fixture
def interpretation_service():
    return ClientCommandService(
        settings=settings,
        client_sessions=Mock(spec=ClientSessionService),
    )


@pytest.mark.parametrize(
    "text",
    [
        "espera 5 segundos para responder as mensagens",
        "Andy, espera 5 segundos para responder as mensagens!",
        "mude a espera para 5 segundos como padrão das respostas",
        "tempo de espera 30 segundos apenas nesta conversa",
    ],
)
def test_complete_short_command_with_complement_defers_semantics(text):
    parsed = parse_owner_grace_control(text)
    assert parsed.status == OwnerControlParseStatus.NOT_CONTROL_COMMAND
    assert parsed.consumed is False
    assert parsed.action is None
    assert parsed.parameters is None


def test_natural_complement_reaches_semantic_interpreter_without_truncation(
    interpretation_service, monkeypatch
):
    text = "espera 5 segundos para responder as mensagens"
    received = []

    def propose(candidate_text):
        received.append(candidate_text)
        return OwnerControlSemanticOutput(
            classification="AMBIGUOUS",
            action=None,
            confidence="high",
        )

    monkeypatch.setattr(settings, "owner_control_semantic_enabled", True)
    monkeypatch.setattr(owner_control_semantic, "_run_model", propose)

    parsed = interpretation_service._interpret(text)

    assert received == [text]
    assert parsed.status == OwnerControlParseStatus.REJECTED
    assert parsed.reason_code == "CONTROL_COMMAND_NEEDS_CLARIFICATION"
    assert parsed.action is None
    assert parsed.parameters is None


@pytest.mark.parametrize("seconds", [5, 30])
def test_exact_shorthand_stays_deterministic(interpretation_service, monkeypatch, seconds):
    monkeypatch.setattr(settings, "owner_control_semantic_enabled", True)
    monkeypatch.setattr(
        owner_control_semantic,
        "_run_model",
        lambda _text: pytest.fail("exact shorthand must not invoke the model"),
    )

    parsed = interpretation_service._interpret(f"espera {seconds}")

    assert parsed.status == OwnerControlParseStatus.MATCHED
    assert parsed.action == OwnerControlAction.SET_OWNER_REPLY_GRACE_SECONDS
    assert parsed.parameters == GraceSecondsParameters(seconds=seconds)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("espera -5 segundos", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera -5 segundos para responder", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 30,5 segundos para responder", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 5.5 segundos para responder", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 5abc para responder", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera +5 segundos", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 5abc", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 5segundos", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 5 segundosabc", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 30,5 segundos", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 5.5 segundos", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera sessenta segundos", "CONTROL_COMMAND_INVALID_VALUE"),
        ("espera 5 ou 10", "CONTROL_COMMAND_AMBIGUOUS"),
        ("mude a espera para 30 ou 60 segundos", "CONTROL_COMMAND_AMBIGUOUS"),
        (
            "espera 5 segundos e retome as respostas automáticas",
            "CONTROL_COMMAND_AMBIGUOUS",
        ),
    ],
)
def test_invalid_values_and_existing_ambiguity_do_not_reach_semantics(
    interpretation_service, monkeypatch, text, reason
):
    monkeypatch.setattr(settings, "owner_control_semantic_enabled", True)
    monkeypatch.setattr(
        owner_control_semantic,
        "_run_model",
        lambda _text: pytest.fail("invalid shorthand must not invoke the model"),
    )

    parsed = interpretation_service._interpret(text)

    assert parsed.status == OwnerControlParseStatus.REJECTED
    assert parsed.reason_code == reason
    assert parsed.action is None
    assert parsed.parameters is None


def test_semantics_disabled_never_executes_a_natural_complement(
    interpretation_service, monkeypatch
):
    monkeypatch.setattr(settings, "owner_control_semantic_enabled", False)
    monkeypatch.setattr(
        owner_control_semantic,
        "_run_model",
        lambda _text: pytest.fail("disabled semantic interpreter must not invoke the model"),
    )

    parsed = interpretation_service._interpret("espera 5 segundos para responder as mensagens")

    assert parsed.status == OwnerControlParseStatus.NOT_CONTROL_COMMAND
    assert parsed.action is None
    assert parsed.parameters is None


def test_semantic_seconds_above_policy_limit_cannot_create_an_override(
    interpretation_service, monkeypatch, session
):
    from sqlalchemy import func, select

    from attention_router.application.owner_control import dispatch_owner_control_action
    from attention_router.application.owner_operational_control import OperationalControlError
    from attention_router.core.events import OperatorAuthority
    from attention_router.core.tenancy import DEFAULT_TENANT_ID
    from attention_router.infrastructure.models import (
        OwnerOperationalControlChangeRow,
        OwnerOperationalControlRow,
    )
    from tests.test_owner_control import OWNER_ACTOR_ID, _install_owner_and_grace

    _install_owner_and_grace(session)
    text = "espera 99999999 segundos para responder"
    received = []

    def propose(candidate_text):
        received.append(candidate_text)
        return OwnerControlSemanticOutput(
            classification="MATCHED",
            action="SET_OWNER_REPLY_GRACE_SECONDS",
            confidence="high",
            seconds=99999999,
        )

    monkeypatch.setattr(settings, "owner_control_semantic_enabled", True)
    monkeypatch.setattr(owner_control_semantic, "_run_model", propose)
    parsed = interpretation_service._interpret(text)
    assert received == [text]
    assert parsed.status == OwnerControlParseStatus.MATCHED
    assert parsed.parameters == GraceSecondsParameters(seconds=99999999)

    with pytest.raises(OperationalControlError, match="GRACE_SECONDS_OUT_OF_POLICY_BOUNDS"):
        dispatch_owner_control_action(
            session,
            tenant_id=DEFAULT_TENANT_ID,
            owner_actor_key=OWNER_ACTOR_ID,
            action=parsed.action,
            parameters=parsed.parameters,
            authority=OperatorAuthority(
                tenant_id=DEFAULT_TENANT_ID,
                operator_actor_id=OWNER_ACTOR_ID,
                authenticated=True,
                roles=["OWNER"],
            ),
            source_channel="parser-regression-test",
            source_event_id="synthetic-seconds-out-of-bounds",
        )

    for row_type in (OwnerOperationalControlRow, OwnerOperationalControlChangeRow):
        assert session.scalar(select(func.count()).select_from(row_type)) == 0
