"""The journey: roadmap, one chapter at a time, daily ticks, background pre-writing, and never getting stuck."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app import main
from app.llm import FakeLLM
from app.safety import PatternOnlySafety
from tests.test_api import GOOD, chat, client, login, make_profile  # noqa: F401  (client is a fixture)

TODAY = datetime.now(timezone.utc).date()


def chapter(title, days=14):
    return {"title": title, "goal": f"Do {title.lower()} a little every day.", "first_step": "Start for 10 minutes today.", "days": days}


PLAN = {"roadmap": [{"year": 2000 + i, "title": f"Milestone {i}", "goal": f"Grow in year {i} of the journey."} for i in range(1, 6)],
        "chapters": [chapter("Daily habit"), chapter("First project", 21), chapter("Show your work")]}


class JourneyFake(FakeLLM):
    """Answers each kind of request with a valid reply, and counts them."""

    def __init__(self):
        super().__init__(reply="I'm proud of you.")
        self.made = {"plan": 0, "refine": 0, "milestone": 0}
        self.fail = set()

    async def generate_json_text(self, system, prompt, schema, temperature, max_tokens):
        self.calls.append({"system": system, "prompt": prompt})
        if "You plan the journey" in system:
            kind, out = "plan", PLAN
        elif "You rewrite the NEXT chapter" in system:
            kind, out = "refine", chapter("Refined chapter", 14)
        elif "You write the chapters for the next milestone" in system:
            kind, out = "milestone", {"chapters": [chapter("Year two habit"), chapter("Year two project"), chapter("Year two share")]}
        else:
            return GOOD                                            # the onboarding plan
        if kind in self.fail:
            raise RuntimeError("Gemini is down")
        self.made[kind] += 1
        return json.dumps(out)


@pytest.fixture
def jf(client):
    f = JourneyFake()
    main.app.dependency_overrides[main.get_llm] = lambda: f
    main.app.dependency_overrides[main.get_safety] = lambda: PatternOnlySafety()
    return f


def day(n):                     # the user's local date n days after today
    return (TODAY + timedelta(days=n)).isoformat()


def journey(client, h, n=0):
    return client.get(f"/me/journey?today={day(n)}", headers=h)


def tick(client, h, n, done=True):
    return client.post("/me/journey/checkin", json={"today": day(n), "done": done}, headers=h)


def walk(client, h, days):
    """Tick every day from day 0 to days-1, as if 'today' moved forward (the server trusts ±1 day, so patch it)."""
    for n in range(days):
        tick(client, h, n)


@pytest.fixture(autouse=True)
def any_day(monkeypatch):
    """Tests move through weeks in seconds: accept the app's date as given."""
    from app import journey as J
    monkeypatch.setattr(J, "user_today", lambda d: d or TODAY)


# ---------- creating it ----------

def test_needs_a_future_self_first(client, jf):
    h = login(client)
    assert journey(client, h).status_code == 409


def test_first_open_writes_the_roadmap_and_the_first_chapters(client, jf):
    h, _ = make_profile(client)
    v = journey(client, h).json()
    assert jf.made["plan"] == 1
    assert [m["state"] for m in v["roadmap"]] == ["now", "later", "later", "later", "later"]
    assert v["roadmap"][-1]["year"] == 2031                      # years are fixed by code, ending in 2031
    assert [c["state"] for c in v["chapters"]] == ["now", "later", "later"]
    c = v["current"]
    assert c["title"] == "Daily habit" and c["day"] == 1 and c["days_total"] == 14 and c["shown_up"] == 0

    journey(client, h)                                           # opening it again doesn't write it again
    assert jf.made["plan"] == 1


def test_if_the_ai_fails_a_template_journey_still_works(client, jf):
    jf.fail.add("plan")
    h, _ = make_profile(client)
    v = journey(client, h).json()
    assert len(v["roadmap"]) == 5 and v["current"] is not None   # built from the onboarding plan


# ---------- daily ticks ----------

def test_one_tick_per_day_and_it_can_be_undone(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    assert tick(client, h, 0).json()["current"]["shown_up"] == 1
    assert tick(client, h, 0).json()["current"]["shown_up"] == 1          # double tap: still one
    v = tick(client, h, 0, done=False).json()["current"]
    assert v["shown_up"] == 0 and not v["today_done"]


def test_progress_counts_days_and_ticks(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    tick(client, h, 0), tick(client, h, 2)
    c = journey(client, h, 4).json()["current"]
    assert c["day"] == 5 and c["shown_up"] == 2 and not c["can_move_on"]


# ---------- no speed-running ----------

def test_a_chapter_cannot_end_before_its_days(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    walk(client, h, 5)
    r = client.post("/me/journey/next", json={"today": day(5)}, headers=h)
    assert r.status_code == 409 and "isn't over" in r.json()["detail"]


def test_moving_on_opens_the_next_chapter(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    walk(client, h, 14)
    v = journey(client, h, 13).json()
    assert v["current"]["can_move_on"] and v["current"]["doing_well"]
    v = client.post("/me/journey/next", json={"today": day(14)}, headers=h).json()
    assert [c["state"] for c in v["chapters"]] == ["done", "now", "later"]
    assert v["current"]["number"] == 2 and v["current"]["day"] == 1 and v["current"]["shown_up"] == 0


# ---------- writing ahead, in the background ----------

def test_next_chapter_is_written_in_the_background_at_70_percent(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    walk(client, h, 9)                                           # day 9 of 14: under 70%, nothing written
    assert jf.made["refine"] == 0
    tick(client, h, 9)                                           # day 10 = ceil(0.7 * 14): write chapter 2 now
    assert jf.made["refine"] == 1
    walk(client, h, 14)                                          # more ticks never write it twice
    assert jf.made["refine"] == 1
    v = client.post("/me/journey/next", json={"today": day(14)}, headers=h).json()
    assert v["current"]["title"] == "Refined chapter"           # opened instantly from the draft
    assert jf.made["refine"] == 1


def test_if_the_draft_failed_it_is_written_when_moving_on(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    jf.fail.add("refine")
    walk(client, h, 14)                                          # background attempt fails
    jf.fail.discard("refine")
    v = client.post("/me/journey/next", json={"today": day(14)}, headers=h).json()
    assert v["current"]["title"] == "Refined chapter"           # written on demand
    assert jf.made["refine"] == 1


def test_if_writing_fails_completely_the_outline_is_used(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    jf.fail.add("refine")
    walk(client, h, 14)
    v = client.post("/me/journey/next", json={"today": day(14)}, headers=h).json()
    assert v["current"]["title"] == "First project"             # the outline from the first plan: never stuck


# ---------- milestones ----------

def finish_milestone(client, h):
    start = 0
    for _ in range(3):
        v = journey(client, h, start).json()
        days = v["current"]["days_total"]
        for n in range(start, start + days):
            tick(client, h, n)
        start += days
        v = client.post("/me/journey/next", json={"today": day(start)}, headers=h).json()
    return v


def test_after_the_last_chapter_the_next_milestone_begins(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    v = finish_milestone(client, h)
    assert jf.made["milestone"] == 1                             # written in the background during chapter 3
    assert v["milestone"] == 2
    assert [m["state"] for m in v["roadmap"]][:2] == ["done", "now"]
    assert v["current"]["title"] == "Year two habit" and v["current"]["number"] == 1


def test_next_milestone_falls_back_to_template_chapters(client, jf):
    jf.fail.add("milestone")
    h, _ = make_profile(client)
    journey(client, h)
    v = finish_milestone(client, h)
    assert v["milestone"] == 2 and v["current"]["title"] == "Keep showing up"


# ---------- more time, never a fail ----------

def test_extend_adds_seven_days_up_to_a_limit(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    for expected in (21, 28, 35):
        r = client.post("/me/journey/extend", json={"today": day(0)}, headers=h)
        assert r.json()["current"]["days_total"] == expected
    assert client.post("/me/journey/extend", json={"today": day(0)}, headers=h).status_code == 409


def test_few_ticks_is_not_doing_well_but_can_still_move_on(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    tick(client, h, 0)
    c = journey(client, h, 13).json()["current"]
    assert c["can_move_on"] and not c["doing_well"]              # the app offers more time or a smaller chapter
    assert client.post("/me/journey/next", json={"today": day(14)}, headers=h).status_code == 200


# ---------- future-you knows where you are ----------

def test_the_chat_knows_the_current_chapter(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    tick(client, h, 0)
    chat(client, h, "how am I doing?")
    system = jf.calls[-1]["system"]
    assert "Daily habit" in system and "showed up 1 days" in system


def test_deleting_the_account_deletes_the_journey(client, jf):
    h, _ = make_profile(client)
    journey(client, h)
    tick(client, h, 0)
    assert client.delete("/me", headers=h).status_code == 204
    again, _ = make_profile(client)
    v = journey(client, again).json()
    assert v["current"]["shown_up"] == 0 and jf.made["plan"] == 2      # a brand-new journey
