"""A no-AI plan built from the user's own traits. Used when Gemini fails."""
from .ai_schemas import Chapter, FuturePlan


def fallback_plan(a: dict) -> FuturePlan:
    t1, t2, t3 = a["traits"]
    return FuturePlan(
        values=[t1, t2, t3],
        habits=[
            f"10 minutes of being {t1} on purpose",
            f"One small {t2} action before noon",
            f"Write one line about a moment you were {t3}",
        ],
        chapters=[
            Chapter(title="The Decision",
                    goal="Decide that becoming this version of you is the plan, not a someday.",
                    first_step="Write down, in one line, who you are becoming.", days=7),
            Chapter(title="Small Daily Steps",
                    goal="Turn your three traits into small daily habits.",
                    first_step=f"Do one small {t1} thing today.", days=21),
            Chapter(title="Becoming Real",
                    goal="Let the habits add up until they feel like you.",
                    first_step="Look back at your first week and keep what worked.", days=30),
        ],
        today_note=f"Be {t1} today in one small way. That's how I started.",
    )