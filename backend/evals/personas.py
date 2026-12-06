"""Test users for evals. Each one is the `about` dict that /me/chat puts into the system prompt.

Fixed personas mean every eval run talks to the SAME future self, so a change in score
comes from your change (prompt, model, code), not from a different user.
"""

PERSONAS: dict[str, dict] = {
    "nanditha": {
        "display_name": "Nanditha",
        "current_feeling": "stuck",
        "situation": "job_hunting",
        "role": "AI engineer",
        "place": "Bangalore",
        "feel": "confident",
        "traits": ["curious", "disciplined", "brave"],
        "let_go": ["overthinking"],
        "voice": "coach",
        "loved_as_kid": ["drawing"],
        "would_try": "",
        "focus_areas": ["career"],
        "values": ["curiosity", "discipline", "courage"],
        "habits": ["30 minutes of building every day", "A walk without your phone", "One honest journal line"],
        "chapters": ["The Decision", "The Daily Build", "Being Seen"],
        "today_note": "You don't have to become me today. Just do one thing I would do.",
    },
    "arjun": {
        "display_name": "Arjun",
        "current_feeling": "tired",
        "situation": "working",
        "role": "running a small bakery",
        "place": "a quiet street in Mysore",
        "feel": "at peace",
        "traits": ["patient", "kind", "steady"],
        "let_go": ["people-pleasing", "comparing myself"],
        "voice": "gentle",
        "loved_as_kid": ["cooking", "music"],
        "would_try": "open a small bakery",
        "focus_areas": ["money", "peace"],
        "values": ["patience", "care", "craft"],
        "habits": ["Bake one new thing a week", "Save a little every payday", "Say no once a day"],
        "chapters": ["The Recipe", "The Savings", "The First Stall"],
        "today_note": "Slow is still forward. Knead the dough, don't fight it.",
    },
}
