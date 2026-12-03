"""Builds the prompts for chatting with the future self."""
import json
from pathlib import Path

CHAT_PROMPT_VERSION = "chat_v1"
CHAT_TEMPERATURE = 0.9      # shared by /me/chat and the evals, so they test the real settings
CHAT_MAX_TOKENS = 400

_DIR = Path(__file__).parent

WHO = {"user": "Present me", "future": "You (future me)"}


def chat_system(about: dict) -> str:
    """The rules + who this future self is."""
    rules = (_DIR / f"{CHAT_PROMPT_VERSION}.txt").read_text(encoding="utf-8")
    profile = json.dumps(about, ensure_ascii=False, indent=2)
    return f"{rules}\n<profile>\n{profile}\n</profile>"


def chat_prompt(history: list[tuple[str, str]], message: str) -> str:
    """The recent conversation + the new message."""
    lines = [f"{WHO[role]}: {content}" for role, content in history]
    past = "\n".join(lines) if lines else "(this is your first conversation)"
    return (
        f"<history>\n{past}\n</history>\n"
        f"<message>\n{message}\n</message>\n"
        "Reply as their future self."
    )