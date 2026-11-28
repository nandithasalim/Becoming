"""The future-self story, built from the user's own answers. No AI."""


def build_story(a: dict) -> str:
    t1, t2, t3 = a["traits"]
    let_go = " and ".join(a["let_go"])          # ["overthinking", "fear"] → "overthinking and fear"
    return (
        f"It's 2031. My life now: {a['role']}, in {a['place']}. Most days I feel {a['feel']}. "
        f"It didn't happen by luck. It happened because I kept being {t1}, {t2} and {t3}, "
        "one ordinary day at a time. "
        f"I don't carry {let_go} the way you do now. I put it down, little by little. "
        "You don't need to see the whole path yet. You only need the next small step, and then the one after it."
    )