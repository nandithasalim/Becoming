"""Database tables."""
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    email: str = Field(index=True, unique=True)
    name: str = ""
    google_sub: str | None = Field(default=None, index=True, unique=True)  # Google's stable user id
    created_at: datetime = Field(default_factory=now)
    last_login_at: datetime = Field(default_factory=now)


class FutureSelf(SQLModel, table=True):
    """Everything a user told us about themselves and who they want to become (one per user).

    Single answers are plain text columns. Multi-pick answers are JSON lists.
    Any answer can be a preset (see questions.py) or the user's own typed text.
    Phase 2 adds the AI-generated story, traits and chapter roadmap.
    """

    __tablename__ = "future_selves"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True, unique=True)

    # Screen 1 · You, now (required)
    display_name: str
    current_feeling: str = Field(index=True)   # see questions.CURRENT_FEELING, or typed
    situation: str = Field(index=True)         # "student" | "working" | "job_hunting" | "at_home" | typed

    # Screen 2 · Future you (required)
    role: str
    place: str
    feel: str

    # Screen 3 · Who they are (required)
    traits: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))   # exactly 3
    let_go: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))   # 1 to 5
    voice: str                                  # "gentle" | "coach" | "wise"

    # Screen 4 · The dream (optional)
    loved_as_kid: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    would_try: str = ""
    focus_areas: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))  # up to 3
    dream_done_at: datetime | None = None       # None = skipped, so we can gently ask again later

    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)

class FutureSelfProfile(SQLModel, table=True):
    """What Gemini wrote about a user's future self (one per user)."""

    __tablename__ = "future_self_profiles"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True, unique=True)

    # What Gemini wrote (same fields as FutureSelfDraft)
    story: str
    values: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    habits: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    chapters: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    today_note: str

    # The receipt: how it was made
    prompt_version: str
    model: str
    answers_hash: str = Field(max_length=64, index=True)

    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)

class Message(SQLModel, table=True):

    __tablename__ = "messages"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    role: str = Field(max_length=10)          # "user" or "future"
    content: str
    created_at: datetime = Field(default_factory=now, index=True)

class MemoryFact(SQLModel, table=True):
    """One lasting thing future-you remembers about the user ("sister Anu's wedding is on 14 Feb").

    `embedding` is the fact as a vector (a list of numbers that captures its meaning), kept as JSON so it
    works on SQLite and Postgres alike. A user has at most a few hundred facts, so we compare vectors in
    Python; pgvector would only matter at tens of thousands per user.
    """

    __tablename__ = "memory_facts"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    text: str
    embedding: list[float] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class ChatSummary(SQLModel, table=True):
    """A running summary of the older chat (one per user): what fell out of the last-10-messages window."""

    __tablename__ = "chat_summaries"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True, unique=True)
    summary: str = ""
    covered_until: datetime | None = None    # every message up to this time is already in the summary
    memory_version: str = ""
    updated_at: datetime = Field(default_factory=now)


class Feedback(SQLModel, table=True):
    """What users tell us from the app's feedback box."""

    __tablename__ = "feedback"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    text: str
    page: str = ""
    created_at: datetime = Field(default_factory=now)


# ---------- the journey: a 5-year roadmap, walked one chapter at a time ----------

class Journey(SQLModel, table=True):
    """One per user: the 5 yearly milestones to 2031, and which one they're on."""

    __tablename__ = "journeys"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True, unique=True)
    roadmap: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))  # [{year,title,goal}]
    milestone: int = 1                       # 1..5: the milestone being walked now
    next_status: str = "not_started"         # pre-writing the NEXT milestone's chapters: not_started/writing/ready/failed
    made_by: str = ""                        # the model, or "template" if the AI failed
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class JourneyChapter(SQLModel, table=True):
    """One chapter of one milestone. Locked until the one before it is finished."""

    __tablename__ = "journey_chapters"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    milestone: int
    number: int                              # 1.. within its milestone
    title: str
    goal: str
    first_step: str
    days: int                                # planned length, 14 to 30
    extra_days: int = 0                      # added when the user asks for more time
    status: str = "locked"                   # locked / active / done
    refine_status: str = "not_started"       # rewriting it from real progress before it opens: not_started/writing/ready/failed
    started_on: date | None = None           # the user's local date when it opened
    finished_on: date | None = None
    created_at: datetime = Field(default_factory=now)


class ChapterCheckin(SQLModel, table=True):
    """'I showed up today': at most one per chapter per day."""

    __tablename__ = "chapter_checkins"
    __table_args__ = (UniqueConstraint("chapter_id", "day", name="uq_checkin_chapter_day"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    chapter_id: uuid.UUID = Field(foreign_key="journey_chapters.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    day: date
    created_at: datetime = Field(default_factory=now)
