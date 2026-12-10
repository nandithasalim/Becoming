"""Future Self API: accounts, onboarding answers, and the AI future-self profile."""
import hashlib
import json
import logging
from functools import lru_cache
import time
import uuid
from datetime import timedelta
from .observe import event, purpose, request_id, setup_logging
from fastapi import Depends, FastAPI, HTTPException, status, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from sqlmodel import Session, func, select

from . import questions as Q
from .ai_schemas import FuturePlan
from .auth import create_token, current_user, upsert_user, verify_google_token
from .config import Settings, get_settings
from .db import get_session
from .fallback import fallback_plan
from .llm import LLM
from .models import FutureSelf, FutureSelfProfile, User, now
from .prompts.future_self import PROMPT_VERSION, system_prompt, user_prompt
from .repair import generate_valid
from . import memory
from .safety import SafetyChecker, safe_reply
from .schemas import (
    AnswersIn, AnswersOut, ChatIn, DevLogin, Dream, FeedbackIn, FutureSelfProfileOut,
    GoogleLogin, JourneyDayIn, MemoriesOut, MemoryFactOut, MeOut, MessageOut, StatsOut, TokenOut, UserOut,
)
from .stats import usage
from .story import build_story
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from .db import get_engine, get_session
from .models import (ChapterCheckin, ChatSummary, Feedback, FutureSelf, FutureSelfProfile, Journey, JourneyChapter,
                     MemoryFact, Message, User, now)
from . import journey as J
from .prompts.chat import CHAT_MAX_TOKENS, CHAT_TEMPERATURE, chat_prompt, chat_system

setup_logging(get_settings().log_file)
log = logging.getLogger(__name__)

app = FastAPI(title="Future Self API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_list,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def give_ticket(request: Request, call_next):
    """Give every request a ticket number, and log one line when it's answered."""
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    request_id.set(rid)                          # pin the badge: every log line now shows it
    started = time.perf_counter()                # start the stopwatch

    response = await call_next(request)          # run the real endpoint

    ms = round((time.perf_counter() - started) * 1000)
    response.headers["X-Request-ID"] = rid       # send the ticket back to the browser
    event(log, "request", method=request.method, path=request.url.path,
          status=response.status_code, ms=ms)
    return response


def user_out(u: User) -> UserOut:
    return UserOut(id=u.id, email=u.email, name=u.name)


def answers_out(fs: FutureSelf | None) -> AnswersOut | None:
    if fs is None:
        return None
    return AnswersOut(
        display_name=fs.display_name, current_feeling=fs.current_feeling, situation=fs.situation,
        role=fs.role, place=fs.place, feel=fs.feel,
        traits=fs.traits, let_go=fs.let_go, voice=fs.voice,
        loved_as_kid=fs.loved_as_kid, would_try=fs.would_try, focus_areas=fs.focus_areas,
        dream_done=fs.dream_done_at is not None, updated_at=fs.updated_at,
    )


def find_future_self(session: Session, user: User) -> FutureSelf | None:
    return session.exec(select(FutureSelf).where(FutureSelf.user_id == user.id)).first()


def apply_dream(fs: FutureSelf, dream: Dream) -> None:
    fs.loved_as_kid = dream.loved_as_kid
    fs.would_try = dream.would_try
    fs.focus_areas = dream.focus_areas
    fs.dream_done_at = now()


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/docs")


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/questions")
def get_questions() -> dict:
    """The preset choices for every question, so the app and the API never disagree."""
    return {
        "current_feeling": Q.CURRENT_FEELING, "situation": Q.SITUATION,
        "role": Q.ROLE, "place": Q.PLACE, "feel": Q.FEEL,
        "traits": Q.TRAITS, "let_go": Q.LET_GO, "voice": Q.VOICE,
        "loved_as_kid": Q.LOVED_AS_KID, "focus_areas": Q.FOCUS_AREAS,
        "limits": {"traits": Q.TRAITS_COUNT, "focus_areas": Q.MAX_FOCUS, "list": Q.MAX_LIST, "text": Q.MAX_TEXT},
    }


@app.post("/auth/google", response_model=TokenOut)
def login_google(body: GoogleLogin, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)):
    if not settings.google_client_id:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Google sign-in is not configured")
    from google.auth.exceptions import GoogleAuthError, TransportError

    try:
        claims = verify_google_token(body.credential, settings.google_client_id)
    except TransportError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not reach Google, try again")
    except (ValueError, GoogleAuthError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid Google sign-in")
    user = upsert_user(session, email=claims["email"], name=claims.get("name", ""), google_sub=claims["sub"])
    return TokenOut(token=create_token(user.id, settings), user=user_out(user))


@app.post("/auth/dev", response_model=TokenOut)
def login_dev(body: DevLogin, session: Session = Depends(get_session), settings: Settings = Depends(get_settings)):
    """Email-only login for local development. Disabled unless DEV_LOGIN=true."""
    if not settings.dev_login:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    user = upsert_user(session, email=body.email, name=body.name, google_sub=None)
    return TokenOut(token=create_token(user.id, settings), user=user_out(user))


@app.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user), session: Session = Depends(get_session)):
    return MeOut(user=user_out(user), answers=answers_out(find_future_self(session, user)))


@app.put("/me/answers", response_model=AnswersOut)
def save_answers(body: AnswersIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Save screens 1-3 (and screen 4 if it is included). Sending it again overwrites."""
    data = body.model_dump(exclude={"dream"})
    fs = find_future_self(session, user)
    if fs is None:
        fs = FutureSelf(user_id=user.id, **data)
    else:
        for k, v in data.items():
            setattr(fs, k, v)
        fs.updated_at = now()
    if body.dream is not None:
        apply_dream(fs, body.dream)
    session.add(fs)
    session.commit()
    session.refresh(fs)
    return answers_out(fs)


@app.put("/me/dream", response_model=AnswersOut)
def save_dream(body: Dream, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Screen 4 later, for people who tapped "Skip for now"."""
    fs = find_future_self(session, user)
    if fs is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Answer the first questions before the dream")
    apply_dream(fs, body)
    fs.updated_at = now()
    session.add(fs)
    session.commit()
    session.refresh(fs)
    return answers_out(fs)

@lru_cache
def get_llm() -> LLM:
    """One LLM for the whole app. Tests swap it for FakeLLM."""
    return LLM()


def get_safety(llm: LLM = Depends(get_llm)) -> SafetyChecker:
    """The crisis check for /me/chat. Tests swap it for PatternOnlySafety."""
    return SafetyChecker(llm)


def answers_hash(answers: dict) -> str:
    """A fingerprint of the answers + prompt version."""
    text = json.dumps(answers, sort_keys=True, ensure_ascii=False) + "|" + PROMPT_VERSION
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@app.post("/me/future-self", response_model=FutureSelfProfileOut)
async def make_future_self(
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
    llm: LLM = Depends(get_llm),
):
    """Create the future-self profile, or reuse the saved one if the answers haven't changed."""
    fs = find_future_self(session, user)
    if fs is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Answer the questions first")

    answers = answers_out(fs).model_dump(exclude={"dream_done", "updated_at"})
    h = answers_hash(answers)

    profile = session.exec(
        select(FutureSelfProfile).where(FutureSelfProfile.user_id == user.id)
    ).first()

    if profile is not None and profile.answers_hash == h:
        return FutureSelfProfileOut.model_validate(profile, from_attributes=True)   # cache hit

    # 1. Story: always the template
    story = build_story(answers)

    # 2. Plan: Gemini with repair, or the backup
    try:
        with purpose("profile"):
            plan = await generate_valid(
                llm,
                system=system_prompt(),
                prompt=user_prompt(answers),
                schema=FuturePlan,
                temperature=0.8,
                max_tokens=1500,
            )
        version, saved_hash, made_by = PROMPT_VERSION, h, llm.model
    except Exception:
        log.exception("AI plan failed, using the fallback plan")
        plan = fallback_plan(answers)
        version, saved_hash, made_by = "fallback", "", "template"

    # 3. Join them for the table
    data = {**plan.model_dump(), "story": story}

    if profile is None:
        profile = FutureSelfProfile(user_id=user.id, **data,
                                    prompt_version=version, model=made_by, answers_hash=saved_hash)
    else:
        for k, v in data.items():
            setattr(profile, k, v)
        profile.prompt_version = version
        profile.model = made_by
        profile.answers_hash = saved_hash
        profile.updated_at = now()

    session.add(profile)
    session.commit()
    session.refresh(profile)
    return FutureSelfProfileOut.model_validate(profile, from_attributes=True)

HISTORY = 10   # how many past messages future-you remembers


def over_limit(session: Session, user_id, settings: Settings) -> str | None:
    """'hour' or 'day' if this user already sent too many messages in that window, else None."""
    t = now()
    for window, since, limit in (("hour", t - timedelta(hours=1), settings.chat_limit_per_hour),
                                 ("day", t - timedelta(days=1), settings.chat_limit_per_day)):
        sent = session.exec(select(func.count()).select_from(Message).where(
            Message.user_id == user_id, Message.role == "user", Message.created_at >= since)).one()
        if sent >= limit:
            return window
    return None


def sse(data: dict) -> str:
    """One SSE event: 'data: {json}' + an empty line."""
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/me/chat")
async def chat(
    body: ChatIn,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
    llm: LLM = Depends(get_llm),
    safety: SafetyChecker = Depends(get_safety),
    settings: Settings = Depends(get_settings),
):
    """Talk to your future self. The reply streams back over SSE."""
    # 1. Check there's a future self to talk to
    fs = find_future_self(session, user)
    profile = session.exec(
        select(FutureSelfProfile).where(FutureSelfProfile.user_id == user.id)
    ).first()
    if fs is None or profile is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Meet your future self first")

    # 2. The last 10 messages, oldest first
    history = [(m.role, m.content) for m in last_messages(session, user.id, HISTORY)]

    # 2b. Per-user limits (protects the Gemini budget). A crisis message is NEVER blocked: over the limit,
    #     the full safety check (patterns + classifier) runs first, and only a non-crisis message gets a 429.
    checked = None
    over = over_limit(session, user.id, settings)
    if over:
        checked = await safety.check(history, body.message)
        if checked[0] != "crisis":
            event(log, "rate_limited", window=over)
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                                "You've talked a lot today. Rest a little; I'll be here." if over == "day"
                                else "Let's slow down for a bit. Come back in a little while.")

    # 3. Save the user's message
    session.add(Message(user_id=user.id, role="user", content=body.message))
    session.commit()

    # 3b. Safety first: a possible crisis gets a fixed, pre-written reply, never the chat model
    risk, source = checked or await safety.check(history, body.message)
    if risk == "crisis":
        event(log, "crisis_detected", source=source)          # never log the message itself
        user_id = user.id
        reply = safe_reply(fs.display_name)                   # fixed text, only their name filled in

        async def safe_events():
            with Session(get_engine()) as s:
                msg = Message(user_id=user_id, role="future", content=reply)
                s.add(msg)
                s.commit()
                s.refresh(msg)
                msg_id = str(msg.id)
            yield sse({"text": reply})
            yield sse({"done": True, "id": msg_id, "safety": True})

        return StreamingResponse(safe_events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # 4. Build the prompt
    about = {
        **answers_out(fs).model_dump(exclude={"dream_done", "updated_at"}),
        "values": profile.values,
        "habits": profile.habits,
        "chapters": [c["title"] for c in profile.chapters],
        "journey": J.chat_context(session, user.id),          # where they are now: milestone, chapter, progress
        "today_note": profile.today_note,
    }
    # 4b. Long-term memory: the running summary + the facts that matter for this message.
    #     If memory fails, future-you still answers (from the last 10 messages only).
    try:
        recalled = await memory.recall(session, llm, user.id, body.message)
    except Exception:
        log.exception("memory recall failed; answering without long-term memory")
        recalled = None
    system = chat_system(about)
    prompt = chat_prompt(history, body.message, about=about, memory=memory.memory_block(recalled))
    user_id = user.id

    # 5 + 6. Stream the reply, then save it
    async def events():
        pieces = []
        try:
            # (logged with purpose="stream": a context var can't be held open across `yield`s)
            async for piece in llm.stream_text(system, prompt, temperature=CHAT_TEMPERATURE, max_tokens=CHAT_MAX_TOKENS):
                pieces.append(piece)
                yield sse({"text": piece})
        except Exception:
            log.exception("chat stream failed")
            yield sse({"error": "Your future self lost the signal. Try again."})
            return

        reply = "".join(pieces)
        if not reply.strip():
            yield sse({"error": "Your future self went quiet. Try again."})
            return

        with Session(get_engine()) as s:          # its own session: see below
            msg = Message(user_id=user_id, role="future", content=reply)
            s.add(msg)
            s.commit()
            s.refresh(msg)
            msg_id = str(msg.id)
        yield sse({"done": True, "id": msg_id})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        background=BackgroundTask(memory.update_memory, llm, user_id),   # after the reply: the user never waits
    )

def last_messages(session: Session, user_id, n: int) -> list[Message]:
    """The user's last n messages, oldest first."""
    recent = session.exec(
        select(Message)
        .where(Message.user_id == user_id)
        .order_by(Message.created_at.desc())
        .limit(n)
    ).all()
    return list(reversed(recent))
@app.get("/me/messages", response_model=list[MessageOut])
def get_messages(user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Past chat for the chat page, oldest first."""
    return [
        MessageOut(role=m.role, content=m.content, created_at=m.created_at)
        for m in last_messages(session, user.id, 30)
    ]


# ---------- what future-you remembers (the user can see and delete it) ----------

@app.get("/me/memories", response_model=MemoriesOut)
def get_memories(user: User = Depends(current_user), session: Session = Depends(get_session)):
    row = session.exec(select(ChatSummary).where(ChatSummary.user_id == user.id)).first()
    facts = session.exec(select(MemoryFact).where(MemoryFact.user_id == user.id)
                         .order_by(MemoryFact.created_at.desc())).all()
    return MemoriesOut(summary=row.summary if row else "",
                       facts=[MemoryFactOut(id=f.id, text=f.text, created_at=f.created_at) for f in facts])


@app.delete("/me/memories/{fact_id}", status_code=204)
def forget_fact(fact_id: uuid.UUID, user: User = Depends(current_user), session: Session = Depends(get_session)):
    fact = session.get(MemoryFact, fact_id)
    if fact is None or fact.user_id != user.id:            # someone else's memory looks exactly like a missing one
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such memory")
    session.delete(fact)
    session.commit()
    return Response(status_code=204)


@app.delete("/me/memories", status_code=204)
def forget_everything(user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Wipe long-term memory. The chat history stays; covered_until stays too, so old messages aren't re-learned."""
    for f in session.exec(select(MemoryFact).where(MemoryFact.user_id == user.id)).all():
        session.delete(f)
    row = session.exec(select(ChatSummary).where(ChatSummary.user_id == user.id)).first()
    if row:
        row.summary = ""
        row.updated_at = now()
        session.add(row)
    session.commit()
    return Response(status_code=204)


# ---------- your account ----------

@app.post("/me/feedback", status_code=201)
def send_feedback(body: FeedbackIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    session.add(Feedback(user_id=user.id, text=body.text.strip(), page=body.page))
    session.commit()
    event(log, "feedback", page=body.page)              # the text itself stays in the database only
    return {"ok": True}


@app.delete("/me", status_code=204)
def delete_account(user: User = Depends(current_user), session: Session = Depends(get_session)):
    """Delete the account and EVERYTHING stored about the user. Cannot be undone."""
    for model in (MemoryFact, ChatSummary, Message, Feedback, ChapterCheckin, JourneyChapter, Journey,
                  FutureSelfProfile, FutureSelf):
        for row in session.exec(select(model).where(model.user_id == user.id)).all():
            session.delete(row)
        session.flush()                                  # children first, so foreign keys never complain
    session.delete(user)
    session.commit()
    event(log, "account_deleted")
    return Response(status_code=204)


# ---------- usage numbers (admins only) ----------

@app.get("/admin/stats", response_model=StatsOut)
def admin_stats(user: User = Depends(current_user), session: Session = Depends(get_session),
                settings: Settings = Depends(get_settings)):
    if user.email.lower() not in settings.admin_list:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")   # don't reveal that it exists
    return StatsOut(**usage(session))


# ---------- the journey: roadmap to 2031, one chapter at a time (see journey.py) ----------

def journey_inputs(session: Session, user: User) -> tuple[dict, FutureSelfProfile]:
    fs = find_future_self(session, user)
    profile = session.exec(select(FutureSelfProfile).where(FutureSelfProfile.user_id == user.id)).first()
    if fs is None or profile is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Meet your future self first")
    return answers_out(fs).model_dump(exclude={"dream_done", "updated_at"}), profile


@app.get("/me/journey")
async def get_journey(today: str | None = None, user: User = Depends(current_user),
                      session: Session = Depends(get_session), llm: LLM = Depends(get_llm)):
    """The roadmap, this milestone's chapters, and today's progress. Writes the journey the first time."""
    answers, profile = journey_inputs(session, user)
    day = J.user_today(parse_day(today))
    if session.exec(select(Journey).where(Journey.user_id == user.id)).first() is None:
        await J.create_journey(session, llm, user.id, answers, profile, day)
    return J.view(session, user.id, day)


@app.post("/me/journey/checkin")
def journey_checkin(body: JourneyDayIn, user: User = Depends(current_user),
                    session: Session = Depends(get_session), llm: LLM = Depends(get_llm)):
    """'I showed up today' (done=true) or undo it (done=false). At most one tick per day."""
    answers, _ = journey_inputs(session, user)
    day = J.user_today(body.today)
    ch = J.current_chapter(session, user.id)
    if ch is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "No chapter to check in to")
    existing = session.exec(select(ChapterCheckin).where(ChapterCheckin.chapter_id == ch.id,
                                                         ChapterCheckin.day == day)).first()
    if body.done and existing is None:
        session.add(ChapterCheckin(chapter_id=ch.id, user_id=user.id, day=day))
        try:
            session.commit()
        except Exception:                                # a double tap: the other request already saved it
            session.rollback()
        event(log, "checkin", day=J.day_number(ch, day))
    elif not body.done and existing is not None:
        session.delete(existing)
        session.commit()
    result = J.view(session, user.id, day)
    # after the reply: if the chapter is ~70% through, write what comes next (the user never waits)
    return JSONResponse(jsonable_encoder(result),
                        background=BackgroundTask(J.prepare_next, llm, user.id, answers, day))


@app.post("/me/journey/next")
async def journey_next(body: JourneyDayIn, user: User = Depends(current_user),
                       session: Session = Depends(get_session), llm: LLM = Depends(get_llm)):
    """Finish the current chapter (its days must be up) and open the next one."""
    answers, _ = journey_inputs(session, user)
    day = J.user_today(body.today)
    result = await J.move_on(session, llm, user.id, answers, day)
    if not result["ok"]:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This chapter isn't over yet" if result["reason"] == "too_early" else "No chapter to finish")
    return J.view(session, user.id, day)


@app.post("/me/journey/extend")
def journey_extend(body: JourneyDayIn, user: User = Depends(current_user), session: Session = Depends(get_session)):
    """7 more days for the current chapter (up to 21 extra)."""
    journey_inputs(session, user)
    if not J.extend(session, user.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "This chapter can't be extended further")
    return J.view(session, user.id, J.user_today(body.today))


def parse_day(text: str | None):
    from datetime import date as _date
    try:
        return _date.fromisoformat(text) if text else None
    except ValueError:
        return None
