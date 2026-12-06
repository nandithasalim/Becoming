"""Builds the prompts for chatting with the future self."""
import json
from pathlib import Path

CHAT_PROMPT_VERSION = "chat_v2"   # the version the live app uses
CHAT_TEMPERATURE = 0.9            # shared by /me/chat and the evals, so they test the real settings
CHAT_MAX_TOKENS = 400

_DIR = Path(__file__).parent

WHO = {"user": "Present me", "future": "You (future me)"}

# Versions that repeat a short "who you are" reminder next to every new message.
# Long chats push the system prompt far away; the reminder keeps the persona close (the drift fix).
ANCHORED = {"chat_v2"}


def chat_system(about: dict, version: str = CHAT_PROMPT_VERSION) -> str:
    """The rules + who this future self is."""
    rules = (_DIR / f"{version}.txt").read_text(encoding="utf-8")
    profile = json.dumps(about, ensure_ascii=False, indent=2)
    return f"{rules}\n<profile>\n{profile}\n</profile>"


def persona_anchor(about: dict) -> str:
    """One line that reminds the model who it is, right before it answers."""
    traits = ", ".join(about.get("traits", []))
    return (f"(Remember: you are {about.get('display_name', 'their')}'s future self in 2031: "
            f"{traits}; voice: {about.get('voice', 'gentle')}. Stay in character and stay honest.)")


def chat_prompt(history: list[tuple[str, str]], message: str,
                about: dict | None = None, version: str = CHAT_PROMPT_VERSION, *, memory: str = "") -> str:
    """Long-term memory (if any) + the recent conversation + the new message (+ the persona anchor).

    `memory` is the ready-made <memory> block from app/memory.py (empty = no memory yet).
    """
    lines = [f"{WHO[role]}: {content}" for role, content in history]
    past = "\n".join(lines) if lines else ("(nothing recent)" if memory else "(this is your first conversation)")
    anchor = f"{persona_anchor(about)}\n" if (about and version in ANCHORED) else ""
    return (
        f"{memory}"
        f"<history>\n{past}\n</history>\n"
        f"<message>\n{message}\n</message>\n"
        f"{anchor}"
        "Reply as their future self."
    )
