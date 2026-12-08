"""Usage numbers for the admin: who signed up, who chats, who comes back.

Everything is counted from our own tables (no tracking scripts). "Came back" is the honest retention
number for a resume: of the users whose first message is old enough, how many wrote again later.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, func, select

from .models import Feedback, FutureSelf, Message, User


def utc(d: datetime) -> datetime:
    """SQLite hands back times without a timezone; treat those as UTC."""
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def came_back(first_last: dict, after: timedelta, now: datetime) -> float | None:
    """Share of users (whose first message is at least `after` old) who wrote again at least `after` later."""
    eligible = [(f, l) for f, l in first_last.values() if now - f >= after]
    if not eligible:
        return None
    return round(sum(1 for f, l in eligible if l - f >= after) / len(eligible), 3)


def usage(session: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    users = session.exec(select(func.count()).select_from(User)).one()
    onboarded = session.exec(select(func.count()).select_from(FutureSelf)).one()
    feedback = session.exec(select(func.count()).select_from(Feedback)).one()

    rows = session.exec(select(Message.user_id, Message.role, Message.content, Message.created_at)).all()
    sent = [(uid, utc(at)) for uid, role, _, at in rows if role == "user"]
    crisis = sum(1 for _, role, text, _ in rows if role == "future" and "Tele-MANAS" in text)

    first_last: dict = defaultdict(lambda: None)
    for uid, at in sent:
        f_l = first_last[uid]
        first_last[uid] = (min(f_l[0], at), max(f_l[1], at)) if f_l else (at, at)
    chatted = len(first_last)

    def active(days: int) -> int:
        return len({uid for uid, at in sent if now - at <= timedelta(days=days)})

    return {
        "users": users,
        "onboarded": onboarded,
        "chatted": chatted,
        "active_1d": active(1),
        "active_7d": active(7),
        "messages": len(sent),
        "messages_7d": sum(1 for _, at in sent if now - at <= timedelta(days=7)),
        "avg_messages_per_chatting_user": round(len(sent) / chatted, 1) if chatted else 0.0,
        "came_back_after_1d": came_back(dict(first_last), timedelta(days=1), now),
        "came_back_after_7d": came_back(dict(first_last), timedelta(days=7), now),
        "crisis_replies": crisis,
        "feedback": feedback,
    }
