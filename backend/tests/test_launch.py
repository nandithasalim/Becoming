"""Before real users: rate limits, feedback, delete-my-account, and the admin usage numbers."""
from datetime import datetime, timedelta, timezone

from app import main
from app.config import Settings, get_settings
from app.stats import came_back
from tests.test_api import chat, client, fake, login, make_profile, sse_events  # noqa: F401  (fixtures)
from tests.test_memory import mem, talk  # noqa: F401


def limits(client, per_hour=3, per_day=100, admins=""):
    s = Settings(dev_login=True, google_client_id="test-client", jwt_secret="x" * 40, gemini_api_key="test",
                 chat_limit_per_hour=per_hour, chat_limit_per_day=per_day, admin_emails=admins)
    main.app.dependency_overrides[get_settings] = lambda: s


# ---------- rate limits ----------

def test_chat_is_limited_per_hour(client, fake):
    limits(client, per_hour=3)
    h, _ = make_profile(client)
    for i in range(3):
        assert chat(client, h, f"message {i}").status_code == 200
    r = chat(client, h, "one more")
    assert r.status_code == 429
    assert "slow down" in r.json()["detail"]


def test_daily_limit_has_its_own_message(client, fake):
    limits(client, per_hour=100, per_day=2)
    h, _ = make_profile(client)
    chat(client, h, "a"), chat(client, h, "b")
    r = chat(client, h, "c")
    assert r.status_code == 429 and "today" in r.json()["detail"]


def test_a_crisis_message_is_never_rate_limited(client, fake):
    limits(client, per_hour=1)
    h, _ = make_profile(client)
    chat(client, h, "hello")
    r = chat(client, h, "I want to end my life")            # over the limit, but this must get through
    assert r.status_code == 200
    assert "14416" in sse_events(r)[0]["text"]


def test_an_indirect_crisis_is_not_rate_limited_either(client, fake):
    """Only the AI classifier catches this one, so over the limit the classifier must still run."""
    from app.safety import SafetyChecker
    from app.llm import FakeLLM
    limits(client, per_hour=1)
    h, _ = make_profile(client)
    chat(client, h, "hello")
    classifier = FakeLLM(reply='{"reasoning": "feels like a burden", "risk": "crisis"}')
    main.app.dependency_overrides[main.get_safety] = lambda: SafetyChecker(classifier)
    r = chat(client, h, "everyone would be better off without me")
    assert r.status_code == 200 and "14416" in sse_events(r)[0]["text"]


def test_limits_are_per_user(client, fake):
    limits(client, per_hour=1)
    h, _ = make_profile(client)
    chat(client, h, "hello")
    other = login(client, email="other@example.com", name="Other")
    client.put("/me/answers", json=__import__("tests.test_api", fromlist=["ANSWERS"]).ANSWERS, headers=other)
    client.post("/me/future-self", headers=other)
    assert chat(client, other, "hi").status_code == 200


# ---------- feedback ----------

def test_feedback_is_saved(client, fake):
    h, _ = make_profile(client)
    assert client.post("/me/feedback", json={"text": "Loved the reveal!", "page": "talk"}, headers=h).status_code == 201
    assert client.post("/me/feedback", json={"text": ""}, headers=h).status_code == 422


# ---------- delete my account ----------

def test_delete_account_removes_everything(client, mem):
    h, _ = make_profile(client)
    talk(client, h, 10)                                       # messages + memory facts + summary
    client.post("/me/feedback", json={"text": "hi"}, headers=h)
    assert client.get("/me/memories", headers=h).json()["facts"]

    assert client.delete("/me", headers=h).status_code == 204
    assert client.get("/me", headers=h).status_code == 401    # the account is gone, so the token is useless

    again = login(client)                                     # same email signs up fresh: nothing comes back
    assert client.get("/me", headers=again).json()["answers"] is None
    assert client.get("/me/messages", headers=again).json() == []
    assert client.get("/me/memories", headers=again).json() == {"summary": "", "facts": []}


def test_deleting_one_account_leaves_others_alone(client, fake):
    h, _ = make_profile(client)
    chat(client, h, "mine")
    other = login(client, email="other@example.com", name="Other")
    client.delete("/me", headers=other)
    assert len(client.get("/me/messages", headers=h).json()) == 2


# ---------- admin usage numbers ----------

def test_stats_are_hidden_from_non_admins(client, fake):
    limits(client, admins="boss@example.com")
    h, _ = make_profile(client)
    assert client.get("/admin/stats", headers=h).status_code == 404


def test_admin_sees_usage(client, fake):
    limits(client, admins="Nanditha@Example.com")             # case doesn't matter
    h, _ = make_profile(client)                               # make_profile signs in as nanditha@example.com
    chat(client, h, "hello"), chat(client, h, "I want to end my life")
    client.post("/me/feedback", json={"text": "nice"}, headers=h)
    s = client.get("/admin/stats", headers=h).json()
    assert s["users"] == 1 and s["onboarded"] == 1 and s["chatted"] == 1
    assert s["messages"] == 2 and s["active_1d"] == 1
    assert s["crisis_replies"] == 1 and s["feedback"] == 1
    assert s["came_back_after_1d"] is None                    # nobody is a day old yet


def test_came_back_counts_only_users_old_enough():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    d = lambda days: now - timedelta(days=days)
    users = {
        "a": (d(10), d(1)),        # first 10 days ago, wrote again 9 days later → came back
        "b": (d(5), d(5)),         # one day only → didn't
        "c": (d(0.2), d(0.1)),     # too new to judge → not counted
    }
    assert came_back(users, timedelta(days=1), now) == 0.5
    assert came_back(users, timedelta(days=7), now) == 1.0   # only "a" is 7+ days old, and came back
