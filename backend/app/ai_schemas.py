"""The shapes the AI must reply in. Gemini is told this shape, and Pydantic checks the reply."""
from pydantic import BaseModel, Field


class Chapter(BaseModel):
    """One stage of the journey from today to the future self."""

    title: str = Field(min_length=3, max_length=40)          # e.g. "The Decision"
    goal: str = Field(min_length=10, max_length=200)         # what changes in this chapter
    first_step: str = Field(min_length=5, max_length=140)    # one small first action
    days: int = Field(ge=7, le=30)                           # how long it lasts: 7 to 30 days


class FuturePlan(BaseModel):
    """What Gemini writes: the plan. The story is NOT here: story.py builds it."""

    values: list[str] = Field(min_length=3, max_length=3)
    habits: list[str] = Field(min_length=3, max_length=3)
    chapters: list[Chapter] = Field(min_length=3, max_length=5)
    today_note: str = Field(min_length=20, max_length=200)