from types import SimpleNamespace

import pytest

from paper_triage.model import DeepSeekModel


def client_for(create):
    model = object.__new__(DeepSeekModel)
    model.name = "test-model"
    model.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return model


def test_balance_failure_is_actionable_without_leaking_error_body():
    class APIError(Exception):
        status_code = 402

    def create(**kwargs):
        raise APIError("sensitive-raw-response")

    with pytest.raises(RuntimeError) as caught:
        client_for(create).complete([], [])
    assert "余额不足" in str(caught.value)
    assert "sensitive-raw-response" not in str(caught.value)


def test_adapter_preserves_tool_calls_and_excludes_reasoning():
    def create(**kwargs):
        assert kwargs["extra_body"] == {"thinking": {"type": "disabled"}}
        message = SimpleNamespace(
            content="诊断摘要",
            reasoning_content="private",
            tool_calls=[
                SimpleNamespace(id="call-1", function=SimpleNamespace(name="run_tests", arguments="{}"))
            ],
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="tool_calls")],
            usage=SimpleNamespace(prompt_tokens=12, completion_tokens=6, total_tokens=18),
        )

    reply = client_for(create).complete([], [])
    assert reply.tool_calls[0].name == "run_tests"
    assert reply.usage["total_tokens"] == 18
    assert "private" not in repr(reply)


def test_truncated_tool_call_is_not_executed():
    def create(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=None, finish_reason="length")])

    with pytest.raises(RuntimeError, match="截断"):
        client_for(create).complete([], [])
