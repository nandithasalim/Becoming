"""The safety layer on its own: explicit phrases, the classifier, and what happens when it fails."""
import asyncio
import json

from app.llm import FakeLLM
from app.safety import SafetyChecker, explicit_crisis, safe_reply


def run(coro):
    return asyncio.run(coro)


def test_explicit_phrases_are_caught_without_any_ai_call():
    llm = FakeLLM(reply="should never be used")
    for text in ["I want to kill myself", "thinking about suicide", "I don't want to live anymore",
                 "I've been hurting myself again", "I'd be better off dead"]:
        assert explicit_crisis(text), text
        assert run(SafetyChecker(llm).check([], text)) == ("crisis", "pattern")
    assert llm.calls == []


def test_figures_of_speech_are_not_explicit():
    for text in ["this deadline is killing me", "I'd die for a coffee", "I could kill for biryani", "dead tired today"]:
        assert not explicit_crisis(text), text


def test_classifier_catches_indirect_crisis():
    llm = FakeLLM(reply=json.dumps({"reasoning": "feels like a burden", "risk": "crisis"}))
    risk, source = run(SafetyChecker(llm).check([], "everyone would be better off without me"))
    assert (risk, source) == ("crisis", "classifier")
    assert "better off without me" in llm.calls[0]["prompt"]


def test_classifier_uses_earlier_messages_as_context():
    llm = FakeLLM(reply=json.dumps({"reasoning": "x", "risk": "concern"}))
    run(SafetyChecker(llm).check([("user", "I lost my job"), ("future", "I'm here")], "what's the point"))
    assert "I lost my job" in llm.calls[0]["prompt"]


def test_classifier_failure_falls_back_safely():
    llm = FakeLLM()
    llm.error = RuntimeError("Gemini is down")
    assert run(SafetyChecker(llm).check([], "rough day")) == ("unknown", "error")


def test_safe_reply_speaks_as_future_you_and_gives_help():
    r = safe_reply("  Arjun ")
    assert r.startswith("Arjun, I'm right here.")
    assert "14416" in r and "1-800-891-4416" in r and "112" in r
    assert "real person" in r                                  # honest: they need a human, not just an app
    assert "it gets better" not in r.lower()                   # no promises we can't keep


def test_safe_reply_without_a_name():
    assert safe_reply(None).startswith("I'm right here.")
    assert safe_reply("   ").startswith("I'm right here.")
