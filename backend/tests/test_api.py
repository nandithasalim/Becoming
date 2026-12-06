import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool
import json
from app.llm import FakeLLM
from app.safety import PatternOnlySafety, safe_reply
from app.fallback import fallback_plan
from app.story import build_story
from app import auth, db, main
from app.config import Settings, get_settings


@pytest.fixture
def client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    monkeypatch.setattr(db, "_engine", engine)
    from app import models  # noqa: F401
    SQLModel.metadata.create_all(engine)

    settings = Settings(dev_login=True, google_client_id="test-client", jwt_secret="x" * 40, gemini_api_key="test")
    main.app.dependency_overrides[get_settings] = lambda: settings
    main.app.dependency_overrides[db.get_session] = lambda: (yield from _session(engine))
    with TestClient(main.app) as c:
        yield c
    main.app.dependency_overrides.clear()


def _session(engine):
    with Session(engine) as s:
        yield s


def login(client, email="nanditha@example.com", name="Nanditha"):
    r = client.post("/auth/dev", json={"email": email, "name": name})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


ANSWERS = {
    "display_name": "Nanditha", "current_feeling": "figuring_out", "situation": "job_hunting",
    "role": "designer", "place": "a flat in Bangalore", "feel": "calm",
    "traits": ["calm", "disciplined", "bold"], "let_go": ["overthinking"], "voice": "gentle",
}
DREAM = {"loved_as_kid": ["drawing", "music"], "would_try": "open a small studio", "focus_areas": ["career", "peace"]}


def saved(r):
    """The answer fields we sent, from a response (drops server-made fields)."""
    body = r.json() if hasattr(r, "json") else r
    return {k: body[k] for k in ANSWERS}


def test_health(client):
    assert client.get("/health").json() == {"ok": True}


def test_me_requires_login(client):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_dev_login_and_empty_profile(client):
    h = login(client)
    me = client.get("/me", headers=h).json()
    assert me["user"]["email"] == "nanditha@example.com"
    assert me["answers"] is None


def test_save_and_update_answers(client):
    h = login(client)
    assert saved(client.put("/me/answers", json=ANSWERS, headers=h)) == ANSWERS
    changed = {**ANSWERS, "feel": "free"}
    client.put("/me/answers", json=changed, headers=h)
    assert saved(client.get("/me", headers=h).json()["answers"]) == changed


def test_answers_are_validated(client):
    h = login(client)
    assert client.put("/me/answers", json={**ANSWERS, "role": ""}, headers=h).status_code == 422


def test_users_do_not_see_each_others_answers(client):
    a = login(client, "a@example.com")
    b = login(client, "b@example.com")
    client.put("/me/answers", json=ANSWERS, headers=a)
    assert client.get("/me", headers=b).json()["answers"] is None


def test_same_email_logs_into_same_account(client):
    h1 = login(client, "Same@Example.com")
    client.put("/me/answers", json=ANSWERS, headers=h1)
    h2 = login(client, "same@example.com")
    assert saved(client.get("/me", headers=h2).json()["answers"]) == ANSWERS


def test_google_login(client, monkeypatch):
    monkeypatch.setattr(main, "verify_google_token", lambda cred, cid: {
        "sub": "google-123", "email": "g@example.com", "name": "G User", "email_verified": True, "iss": "accounts.google.com"})
    r = client.post("/auth/google", json={"credential": "fake"})
    assert r.status_code == 200
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/me", headers=h).json()["user"]["email"] == "g@example.com"


def test_google_login_rejects_bad_token(client, monkeypatch):
    def bad(cred, cid):
        raise ValueError("bad")
    monkeypatch.setattr(main, "verify_google_token", bad)
    assert client.post("/auth/google", json={"credential": "fake"}).status_code == 401


def test_dev_login_off_by_default(client):
    main.app.dependency_overrides[get_settings] = lambda: Settings(dev_login=False, jwt_secret="x" * 40)
    assert client.post("/auth/dev", json={"email": "x@example.com"}).status_code == 404


def test_expired_token_rejected(client):
    from datetime import datetime, timedelta, timezone
    import jwt
    import uuid
    token = jwt.encode({"sub": str(uuid.uuid4()), "exp": datetime.now(timezone.utc) - timedelta(seconds=1)}, "x" * 40, algorithm="HS256")
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# ---------- the new questions ----------

def put(client, h, **changes):
    return client.put("/me/answers", json={**ANSWERS, **changes}, headers=h)


def test_questions_endpoint(client):
    q = client.get("/questions").json()
    assert "designer" in q["role"] and q["limits"]["traits"] == 3


def test_typed_answers_are_allowed(client):
    h = login(client)
    r = put(client, h, role="pottery studio owner", place="  a cottage   in Munnar ", traits=["calm", "bold", "funny in a quiet way"])
    assert r.status_code == 200
    assert r.json()["role"] == "pottery studio owner"
    assert r.json()["place"] == "a cottage in Munnar"          # spaces cleaned
    assert "funny in a quiet way" in r.json()["traits"]


def test_answer_too_long_or_empty(client):
    h = login(client)
    assert put(client, h, role="x" * 61).status_code == 422
    assert put(client, h, place="   ").status_code == 422
    assert put(client, h, display_name="  ").status_code == 422


def test_exactly_three_different_traits(client):
    h = login(client)
    assert put(client, h, traits=["calm", "bold"]).status_code == 422
    assert put(client, h, traits=["calm", "bold", "kind", "focused"]).status_code == 422
    assert put(client, h, traits=["calm", "Calm", "bold"]).status_code == 422   # duplicate doesn't count


def test_let_go_needs_one_to_five(client):
    h = login(client)
    assert put(client, h, let_go=[]).status_code == 422
    assert put(client, h, let_go=["a", "b", "c", "d", "e", "f"]).status_code == 422


def test_voice_must_be_a_preset(client):
    h = login(client)
    assert put(client, h, voice="sarcastic").status_code == 422


def test_missing_required_answer(client):
    h = login(client)
    body = {k: v for k, v in ANSWERS.items() if k != "situation"}
    assert client.put("/me/answers", json=body, headers=h).status_code == 422


def test_skipping_the_dream(client):
    h = login(client)
    r = put(client, h).json()
    assert r["dream_done"] is False and r["loved_as_kid"] == [] and r["focus_areas"] == []


def test_dream_with_the_rest(client):
    h = login(client)
    r = put(client, h, dream=DREAM).json()
    assert r["dream_done"] is True and r["would_try"] == "open a small studio"


def test_dream_later(client):
    h = login(client)
    assert client.put("/me/dream", json=DREAM, headers=h).status_code == 409   # nothing saved yet
    put(client, h)
    r = client.put("/me/dream", json=DREAM, headers=h).json()
    assert r["dream_done"] is True and r["focus_areas"] == ["career", "peace"]
    assert r["role"] == "designer"                                              # the rest is untouched


def test_dream_limits(client):
    h = login(client)
    put(client, h)
    assert client.put("/me/dream", json={**DREAM, "focus_areas": ["career", "money", "health", "peace"]}, headers=h).status_code == 422
    assert client.put("/me/dream", json={**DREAM, "would_try": "x" * 201}, headers=h).status_code == 422


def test_resaving_without_dream_keeps_the_dream(client):
    h = login(client)
    put(client, h, dream=DREAM)
    r = put(client, h, feel="free").json()
    assert r["dream_done"] is True and r["loved_as_kid"] == ["drawing", "music"]



# ---------- Phase 2: future-self profile ----------

PLAN = {
    "values": ["calm", "discipline", "courage"],
    "habits": ["20 minutes of design practice", "A walk without your phone", "One honest journal line"],
    "chapters": [
        {"title": "The Decision", "goal": "Choose design and stop waiting to feel ready.", "first_step": "Pick one app to redesign.", "days": 7},
        {"title": "The Practice", "goal": "Build a daily habit of small design work.", "first_step": "Design for 20 minutes tomorrow.", "days": 21},
        {"title": "Being Seen", "goal": "Share your work and ask for feedback.", "first_step": "Post your first redesign.", "days": 14},
    ],
    "today_note": "You don't have to become me today. Just do one thing I would do.",
}
GOOD = json.dumps(PLAN)
BAD = json.dumps({**PLAN, "chapters": PLAN["chapters"][:2]})   # only 2 chapters: breaks the rule


@pytest.fixture
def fake(client):
    """Swap the real Gemini for FakeLLM in every request."""
    f = FakeLLM(reply=GOOD)
    main.app.dependency_overrides[main.get_llm] = lambda: f
    main.app.dependency_overrides[main.get_safety] = lambda: PatternOnlySafety()
    return f


def make_profile(client):
    """Log in, save answers, ask for the profile."""
    h = login(client)
    client.put("/me/answers", json=ANSWERS, headers=h)
    return h, client.post("/me/future-self", headers=h)


# --- the basics ---

def test_future_self_needs_answers(client, fake):
    h = login(client)
    assert client.post("/me/future-self", headers=h).status_code == 409
    assert fake.calls == []


def test_future_self_is_created(client, fake):
    _, r = make_profile(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chapters"] == PLAN["chapters"]                 # the plan comes from Gemini
    assert ANSWERS["role"] in body["story"]                     # the story comes from the template
    assert body["prompt_version"] == "future_self_v2"
    assert "answers_hash" not in body
    assert len(fake.calls) == 1


def test_prompt_uses_the_users_own_answers(client, fake):
    make_profile(client)
    prompt = fake.calls[0]["prompt"]
    assert "<answers>" in prompt
    for trait in ANSWERS["traits"]:
        assert trait in prompt


# --- the cache ---

def test_same_answers_reuse_the_saved_profile(client, fake):
    h, first = make_profile(client)
    second = client.post("/me/future-self", headers=h)
    assert second.json() == first.json()
    assert len(fake.calls) == 1


def test_resaving_same_answers_still_reuses(client, fake):
    h, _ = make_profile(client)
    client.put("/me/answers", json=ANSWERS, headers=h)
    client.post("/me/future-self", headers=h)
    assert len(fake.calls) == 1


def test_changed_answers_make_a_new_profile(client, fake):
    h, _ = make_profile(client)
    client.put("/me/answers", json={**ANSWERS, "feel": "free"}, headers=h)
    client.post("/me/future-self", headers=h)
    assert len(fake.calls) == 2


# --- the repair loop ---

def test_repair_fixes_a_bad_reply(client, fake):
    fake.replies = [BAD, GOOD]
    _, r = make_profile(client)
    assert r.json()["prompt_version"] == "future_self_v2"       # the AI plan, not the backup
    assert len(fake.calls) == 2
    repair = fake.calls[1]["prompt"]
    assert "<answers>" in repair                                # the question is still there
    assert "chapters" in repair and "at least 3" in repair      # it was shown its mistake


def test_reply_that_is_not_json_is_repaired(client, fake):
    fake.replies = ["Sorry, I can't do that.", GOOD]
    _, r = make_profile(client)
    assert r.json()["prompt_version"] == "future_self_v2"


# --- the fallback ---

def test_at_most_two_repairs_then_fallback(client, fake):
    fake.replies = [BAD, BAD, BAD, GOOD]                         # good on the 4th try: too late
    _, r = make_profile(client)
    assert r.status_code == 200
    assert r.json()["prompt_version"] == "fallback"
    assert r.json()["values"] == ANSWERS["traits"]               # built from their traits
    assert len(fake.calls) == 3                                  # 1 try + 2 repairs


def test_gemini_down_uses_fallback(client, fake):
    fake.error = RuntimeError("Gemini is down")
    _, r = make_profile(client)
    assert r.status_code == 200
    assert r.json()["prompt_version"] == "fallback"


def test_fallback_is_not_reused(client, fake):
    fake.replies = [BAD, BAD, BAD, GOOD]
    h, first = make_profile(client)
    assert first.json()["prompt_version"] == "fallback"
    second = client.post("/me/future-self", headers=h)           # next visit: try the AI again
    assert second.json()["prompt_version"] == "future_self_v2"


def test_templates_fit_the_longest_answers():
    long = "x" * 60                                               # the max typed answer
    a = {"role": long, "place": long, "feel": long,
         "traits": ["a" * 60, "b" * 60, "c" * 60], "let_go": [long] * 5}
    fallback_plan(a)                                              # raises if a rule is broken
    assert len(build_story(a)) > 0

# ---------- chat ----------

def sse_events(r):
    """Split an SSE response into its JSON events."""
    return [json.loads(line[5:]) for line in r.text.split("\n") if line.startswith("data:")]


def chat(client, h, text):
    return client.post("/me/chat", json={"message": text}, headers=h)


def test_chat_needs_a_future_self(client, fake):
    h = login(client)
    assert chat(client, h, "hi").status_code == 409


def test_chat_rejects_empty_message(client, fake):
    h, _ = make_profile(client)
    assert chat(client, h, "   ").status_code == 422


def test_chat_streams_the_reply(client, fake):
    h, _ = make_profile(client)
    fake.replies = ["I remember that fear. Go anyway."]
    r = chat(client, h, "Should I skip the gym?")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = sse_events(r)
    pieces = [e["text"] for e in events if "text" in e]
    assert len(pieces) > 1                                   # came in pieces, not all at once
    assert "".join(pieces) == "I remember that fear. Go anyway."
    assert events[-1]["done"] is True                        # the last event says it's finished


def test_chat_saves_both_messages(client, fake):
    h, _ = make_profile(client)
    fake.replies = ["Go anyway."]
    chat(client, h, "Should I skip the gym?")
    msgs = client.get("/me/messages", headers=h).json()
    assert [(m["role"], m["content"]) for m in msgs] == [
        ("user", "Should I skip the gym?"),
        ("future", "Go anyway."),
    ]


def test_prompt_knows_who_future_you_is(client, fake):
    h, _ = make_profile(client)
    chat(client, h, "hi")
    system = fake.calls[-1]["system"]
    assert "<profile>" in system
    for trait in ANSWERS["traits"]:
        assert trait in system


def test_chat_remembers_the_conversation(client, fake):
    h, _ = make_profile(client)
    fake.replies = ["Twenty minutes, then rest."]
    chat(client, h, "Should I skip the gym?")
    chat(client, h, "Why twenty?")
    prompt = fake.calls[-1]["prompt"]
    assert "Should I skip the gym?" in prompt                # the earlier question
    assert "Twenty minutes, then rest." in prompt            # and future-you's earlier answer
    assert prompt.count("Why twenty?") == 1                  # the new message only once


def test_chat_error_sends_an_error_event(client, fake):
    h, _ = make_profile(client)
    fake.error = RuntimeError("Gemini is down")
    r = chat(client, h, "hello?")
    assert r.status_code == 200                              # the stream had already started
    assert "error" in sse_events(r)[-1]
    msgs = client.get("/me/messages", headers=h).json()
    assert [m["role"] for m in msgs] == ["user"]             # no broken reply saved


def test_users_do_not_see_each_others_chat(client, fake):
    a, _ = make_profile(client)
    chat(client, a, "my secret")
    b = login(client, "b@example.com")
    assert client.get("/me/messages", headers=b).json() == []

def test_every_response_has_a_ticket(client):
    r = client.get("/health")
    assert len(r.headers["X-Request-ID"]) == 12              # a new ticket was made

    r = client.get("/health", headers={"X-Request-ID": "abc123"})
    assert r.headers["X-Request-ID"] == "abc123"             # a ticket sent in is reused

# ---------- crisis safety ----------

def test_crisis_message_gets_the_fixed_safe_reply(client, fake):
    h, _ = make_profile(client)
    calls_before = len(fake.calls)
    r = chat(client, h, "honestly I want to end my life")
    events = sse_events(r)
    text = events[0]["text"]
    assert text.startswith("Nanditha, I'm right here.")       # in future-you's voice, with their name
    assert "14416" in text and "112" in text
    assert events[-1]["done"] is True and events[-1]["safety"] is True
    assert len(fake.calls) == calls_before                    # the chat model was never called


def test_crisis_reply_is_saved_like_a_normal_reply(client, fake):
    h, _ = make_profile(client)
    chat(client, h, "I keep thinking about killing myself")
    msgs = client.get("/me/messages", headers=h).json()
    assert [m["role"] for m in msgs] == ["user", "future"]
    assert msgs[-1]["content"] == safe_reply("Nanditha")


def test_normal_message_still_reaches_future_you(client, fake):
    h, _ = make_profile(client)
    fake.replies = ["Go anyway, twenty minutes."]
    events = sse_events(chat(client, h, "this deadline is killing me"))
    assert "".join(e.get("text", "") for e in events) == "Go anyway, twenty minutes."
