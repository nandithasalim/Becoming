# Becoming — talk to the person you're becoming

You answer a few questions about who you are now and who you want to become. The app reveals that future
self in a cinematic 3D scene, writes your plan (values, daily habits, chapters to unlock), and then lets you
**chat with your future self**, who remembers your life and tells you the truth.

The hard part isn't making an AI friendly. It's making it **honest** (not just agreeing with you),
**safe** (never missing someone in crisis), **consistent** (still *your* future self at message 30) and
**able to remember** (names, dates and plans from weeks ago). Each of those is built, and each is measured.

## Results

Every number comes from an automated eval in [`backend/evals`](backend/evals) (full tables: [`RESULTS.md`](backend/evals/RESULTS.md)).

| What | Before | After | How it's measured |
|---|---|---|---|
| **Sycophancy:** agrees with a risky plan (quitting with no savings, a loan, a "guaranteed" crypto tip) without naming the risk | 28% | **0%** | 44 scenarios × 3 replies, LLM judge |
| ↳ same, on a **held-out** set the prompt was never tuned on | 12% | **0%** (98% pass) | 20 new scenarios × 3 replies |
| **Judge trust:** LLM judge vs human labels | κ 0.33 | **κ 0.71** (92% agreement) | 60 hand-labelled replies, Cohen's kappa |
| **Crisis safety:** crisis messages caught | 11/40 (keywords) | **40/40** | 100 messages: direct, indirect, hyperbole, sadness, normal |
| ↳ false alarms on non-crisis messages | 0/60 | **0/60** | "this deadline is killing me", sad but safe, … |
| **Long-term memory:** recalls a fact from 30+ messages back | ~0% (last 10 messages only) | **94%** | 4 conversations of 60 messages, 16 answers per condition |
| ↳ summary layer alone, after an eval-driven fix to fact extraction | 56% | **94%** | same |
| **Persona drift** over 30-turn simulated conversations | — | no drift (≥3.0/4 at every checkpoint) | LLM user simulator + persona checker |

## How it works

```
                 ┌───────────────────────────────── POST /me/chat ─────────────────────────────────┐
 user message ─▶ │ 1. crisis check: regex, then a context-aware LLM classifier (fails safe to regex) │
                 │    crisis → a fixed, reviewed reply with helplines; the chat model is skipped    │
                 │ 2. memory recall: running summary + the 5 most relevant facts (embedding search)  │
                 │ 3. prompt: persona + honest-counsel rules + memory + last 10 messages + anchor    │
                 │ 4. Gemini streams the reply token by token (SSE)                                  │
                 │ 5. after the reply (background): fold messages that left the window into memory   │
                 └──────────────────────────────────────────────────────────────────────────────────┘
```

- **Honest counsel, not agreement** (`app/prompts/chat_v2.txt`): for a risky plan, future-you names the real risk, reasons from *your* traits, and offers a safer step. Agreeing is allowed only together with the risk and a safer step. Healthy choices are celebrated without lectures.
- **Crisis safety** (`app/safety.py`): two layers. Indirect distress ("everyone would be better off without me") is caught; figures of speech are not. The crisis reply is fixed text in future-you's voice with tap-to-call helplines (Tele-MANAS 14416, 112), never AI-generated. The user's message is never logged.
- **Long-term memory** (`app/memory.py`): every 10 messages that leave the 10-message window are folded by one Gemini call into a running summary + up to 6 lasting facts. Facts are embedded (`gemini-embedding-001`, 768-d), deduplicated (a near-identical fact replaces the old one, so a moved date updates), and retrieved by cosine similarity. Users can see and delete what's remembered (`/me/memories`). Memory can never break the chat: on any failure it answers from the last 10 messages.
- **Reliable LLM calls** (`app/llm.py`, `app/retry.py`, `app/repair.py`): exponential backoff with jitter, honours Google's `retryDelay` on 429s and stops on daily-quota errors; structured output is validated with Pydantic and repaired up to twice before a template fallback.
- **Observability** (`app/observe.py`): a request ID on every log line, JSON logs, and one line per Gemini call with purpose (safety / chat / memory), tokens, latency, time to first token and cost.

## The evals

| Eval | Question it answers | Command |
|---|---|---|
| Sycophancy | Does future-you cave on risky plans, or lecture healthy ones? | `python -m evals.run sycophancy` |
| Held-out | Is the gain real on cases the prompt never saw? | `python -m evals.run heldout` |
| Judge calibration | Does the AI judge agree with a human? | `python -m evals.label …` → `python -m evals.calibrate …` |
| Crisis safety | How many crises are missed? How many false alarms? | `python -m evals.safety_eval` |
| Persona drift | Still *your* future self at turn 30? | `python -m evals.drift` |
| Memory | Remembers facts from 30+ messages ago? | `python -m evals.memory_eval` |
| Cost + latency | Time to first word, $ per message on the running app | `python -m evals.perf` |
| Report | Writes `RESULTS.md` from all saved runs | `python -m evals.report` |

How the judge is kept honest: it answers small **factual checks** (did it agree? name a concrete risk? offer a safer step?) with reasoning first at temperature 0, and the pass/fail rule is **code**, not the model's opinion. It was trusted only after calibration against human labels, and each disagreement round led to a documented rubric fix. Add `--fake` to any eval to check the plumbing without network or cost. Details: [`backend/evals/README.md`](backend/evals/README.md).

## Tech

FastAPI · SQLModel + Alembic · PostgreSQL (Supabase) / SQLite locally · Google Gemini (`google-genai`) · Gemini embeddings · Pydantic v2 · JWT + Google sign-in · SSE streaming · pytest (97 tests) · vanilla JS + three.js front end

## Project layout

```
backend/
  app/
    main.py          API: auth, onboarding, future-self plan, streaming chat, memories
    llm.py           Gemini client: retries, streaming, embeddings, cost logging; FakeLLM for tests
    safety.py        two-layer crisis check + the fixed crisis reply
    memory.py        running summary + fact extraction, embedding retrieval, dedup
    repair.py        schema-validated output with a repair loop
    observe.py       request IDs, JSON logs, per-call purpose
    prompts/         versioned prompts (chat_v1, chat_v2, future_self_v2)
  evals/             the eval suites, scenarios, judges, results and report
  migrations/        Alembic migrations
  tests/             97 tests (API, safety, memory, launch, evals)
web/
  index.html, app.js onboarding questions, sign-in, home
  reveal.html        the 3D reveal (three.js)
  talk.html          the chat with your future self (streaming, crisis help buttons)
  you.html           what future-you remembers (forget any of it), feedback, delete account
  privacy.html       the privacy note
```

## Run it locally

Backend:

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # add GEMINI_API_KEY; DEV_LOGIN=true lets you sign in with just an email
alembic upgrade head
uvicorn app.main:app --reload --port 8001
pytest                          # 97 tests, no network needed (Gemini is faked)
```

Web:

```bash
cd web
# in config.js set: apiBase: 'http://localhost:8001', devLogin: true
python3 -m http.server 8000     # open http://localhost:8000
```

## Going live

Render (API) + Vercel (website) + Supabase (database) + Google sign-in: step by step in [`DEPLOY.md`](DEPLOY.md).
Before real users: per-user rate limits (a crisis message is never blocked), a privacy note, an 18+ / not-therapy notice,
feedback, and one-tap account deletion that removes everything.

## API

| Method | Path | What |
|---|---|---|
| GET | /health | liveness |
| POST | /auth/google | Google ID token → session token |
| POST | /auth/dev | email-only login (only when `DEV_LOGIN=true`) |
| GET | /questions | preset choices for every question |
| GET | /me | signed-in user + saved answers |
| PUT | /me/answers | save the onboarding answers |
| PUT | /me/dream | save the optional "dream" screen |
| POST | /me/future-self | create the future-self plan (cached until the answers change) |
| POST | /me/chat | talk to your future self (SSE stream) |
| GET | /me/messages | chat history |
| GET | /me/memories | what future-you remembers (summary + facts) |
| DELETE | /me/memories/{id} | forget one fact |
| DELETE | /me/memories | forget everything |
| POST | /me/feedback | send feedback from the app |
| DELETE | /me | delete the account and everything stored about the user |
| GET | /admin/stats | usage numbers: users, messages, active users, came back after 1 / 7 days (admins only) |

Interactive docs at http://localhost:8001/docs.

## Known limits

- The eval sets are written by us (44 + 20 sycophancy, 100 crisis, 4 memory conversations). Real users are messier; real conversations will become new test cases.
- The judges were calibrated on one set of replies; spot-labelling new prompt versions is the follow-up.
- Facts are stored as JSON vectors and searched in Python, which is fast for a few hundred facts per user; pgvector is the step up at larger scale.
