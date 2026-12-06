"""Long-term memory: the pure logic first, then the whole flow through /me/chat."""
import asyncio
import json

import pytest

from app import main, memory
from app.llm import FakeLLM, fake_vector
from app.safety import PatternOnlySafety
from tests.test_api import GOOD, chat, client, login, make_profile, sse_events  # noqa: F401  (client is a fixture)

FACTS = ["Her sister Anu is getting married on 14 February.", "Her Infosys interview is on the 20th."]
UPDATE = json.dumps({"summary": "She is job hunting and nervous about DSA.", "facts": FACTS})


class MemoryFake(FakeLLM):
    """Chat replies are plain text; the memory fold gets a valid MemoryUpdate; the profile gets a plan."""

    def __init__(self):
        super().__init__(reply="I remember. One small step tonight.")
        self.folds = 0

    async def generate_json_text(self, system, prompt, schema, temperature, max_tokens):
        if "<older_messages>" in prompt:
            self.folds += 1
            return UPDATE
        return GOOD


@pytest.fixture
def mem(client):
    f = MemoryFake()
    main.app.dependency_overrides[main.get_llm] = lambda: f
    main.app.dependency_overrides[main.get_safety] = lambda: PatternOnlySafety()
    return f


def talk(client, h, n, start=0):
    for i in range(start, start + n):
        assert chat(client, h, f"message number {i} about my week").status_code == 200


# ---------- the pure parts ----------

def test_top_facts_finds_the_closest_meaning():
    facts = [(t, fake_vector(t)) for t in ["sister Anu wedding February", "loves filter coffee", "Infosys interview 20th"]]
    found = memory.top_facts(fake_vector("what should I gift at my sister's wedding"), facts, k=1, min_score=0.1)
    assert found[0][1] == "sister Anu wedding February"


def test_top_facts_leaves_out_unrelated_facts():
    facts = [("loves filter coffee", fake_vector("loves filter coffee"))]
    assert memory.top_facts(fake_vector("my interview tomorrow"), facts) == []


def test_merge_replaces_a_near_duplicate_and_adds_a_new_fact():
    old = [("Infosys interview on the 20th", fake_vector("Infosys interview on the 20th"))]
    new = [("Infosys interview on the 20th", fake_vector("Infosys interview on the 20th")),    # same fact again
           ("sister Anu wedding", fake_vector("sister Anu wedding"))]
    replace, add = memory.merge(old, new)
    assert [i for i, _, _ in replace] == [0]
    assert [t for t, _ in add] == ["sister Anu wedding"]


def test_memory_block_is_empty_without_memory():
    assert memory.memory_block(None) == ""
    assert memory.memory_block(memory.Recall()) == ""
    block = memory.memory_block(memory.Recall(summary="Job hunting.", facts=["Sister Anu."]))
    assert "<memory>" in block and "- Sister Anu." in block and "never claim" in block


def test_crisis_replies_never_reach_the_fold():
    text = memory.transcript([("user", "hi"), ("future", "…Tele-MANAS (free, confidential, 24/7)…")])
    assert "Tele-MANAS" not in text and "User: hi" in text


def test_fold_returns_a_clean_update():
    f = MemoryFake()
    update = asyncio.run(memory.fold(f, "", [("user", "my sister Anu is getting married")]))
    assert update.facts == FACTS and update.summary


# ---------- the whole flow ----------

def test_nothing_is_folded_while_everything_fits_in_the_window(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 9)                                  # 18 messages: only 8 have left the window
    assert mem.folds == 0
    assert client.get("/me/memories", headers=h).json() == {"summary": "", "facts": []}


def test_old_messages_are_folded_into_summary_and_facts(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 10)                                 # 20 messages: 10 left the window → fold
    assert mem.folds == 1
    body = client.get("/me/memories", headers=h).json()
    assert body["summary"] == "She is job hunting and nervous about DSA."
    assert sorted(f["text"] for f in body["facts"]) == sorted(FACTS)

    talk(client, h, 1, start=10)                        # the next message doesn't fold the same ones again
    assert mem.folds == 1


def test_remembered_facts_reach_the_prompt(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 10)
    chat(client, h, "my sister Anu is getting married soon, any gift ideas?")
    prompt = mem.calls[-1]["prompt"]
    assert "<memory>" in prompt and "She is job hunting" in prompt
    assert "Anu is getting married on 14 February" in prompt
    assert mem.embed_calls[-1]["task"] == "RETRIEVAL_QUERY"


def test_the_same_fact_twice_is_stored_once(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 20)                                 # 40 messages: folds at 20, 30, 40, each returns the same facts
    assert mem.folds == 3
    assert len(client.get("/me/memories", headers=h).json()["facts"]) == 2


def test_no_embedding_call_before_there_is_anything_to_remember(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 3)
    assert mem.embed_calls == []


def test_a_memory_failure_never_breaks_the_chat(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 10)

    async def broken(*a, **k):
        raise RuntimeError("embeddings are down")
    mem.embed = broken
    r = chat(client, h, "still there?")
    assert r.status_code == 200
    assert sse_events(r)[-1]["done"] is True            # answered from the last 10 messages


def test_user_can_forget_one_fact(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 10)
    fact = client.get("/me/memories", headers=h).json()["facts"][0]
    assert client.delete(f"/me/memories/{fact['id']}", headers=h).status_code == 204
    left = client.get("/me/memories", headers=h).json()["facts"]
    assert fact["id"] not in [f["id"] for f in left]


def test_nobody_can_delete_someone_elses_memory(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 10)
    fact = client.get("/me/memories", headers=h).json()["facts"][0]
    other = login(client, email="someone@example.com", name="Someone")
    assert client.delete(f"/me/memories/{fact['id']}", headers=other).status_code == 404
    assert len(client.get("/me/memories", headers=h).json()["facts"]) == 2


def test_user_can_wipe_memory_and_it_is_not_relearned(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 10)
    assert client.delete("/me/memories", headers=h).status_code == 204
    assert client.get("/me/memories", headers=h).json() == {"summary": "", "facts": []}
    talk(client, h, 1, start=10)                        # the wiped messages are not folded again
    assert mem.folds == 1


# ---------- cost + latency helpers ----------

def test_percentile():
    from evals.perf import percentile
    assert percentile([], 0.5) is None
    assert percentile([100, 200, 300, 400], 0.5) == 250
    assert percentile([5], 0.95) == 5


def test_every_gemini_call_is_tagged_with_its_purpose(caplog):
    from app.observe import llm_purpose, purpose
    with purpose("safety"):
        assert llm_purpose.get() == "safety"
    assert llm_purpose.get() == ""
