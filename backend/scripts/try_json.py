"""Try the real Gemini: template story + AI plan (with the repair loop)."""
import asyncio
import logging

from app.ai_schemas import FuturePlan
from app.llm import LLM
from app.prompts.future_self import PROMPT_VERSION, system_prompt, user_prompt
from app.repair import generate_valid
from app.story import build_story

logging.basicConfig(level=logging.INFO)   # shows token logs and any "AI reply invalid" warnings

answers = {
    "display_name": "Nanditha", "current_feeling": "stuck", "situation": "job_hunting",
    "role": "AI engineer", "place": "Bangalore", "feel": "confident",
    "traits": ["curious", "disciplined", "brave"], "let_go": ["overthinking"],
    "voice": "coach", "loved_as_kid": ["drawing"], "would_try": "", "focus_areas": ["career"],
}


async def main():
    print("PROMPT:", PROMPT_VERSION, "\n")

    # 1. The story: template, no AI
    print("STORY:", build_story(answers), "\n")

    # 2. The plan: Gemini, checked, repaired up to 2 times
    plan = await generate_valid(
        LLM(),
        system=system_prompt(),
        prompt=user_prompt(answers),
        schema=FuturePlan,
        temperature=0.8,
        max_tokens=1500,
    )
    print("VALUES:", plan.values)
    print("HABITS:", plan.habits)
    for c in plan.chapters:
        print(f"- {c.title} ({c.days} days): {c.first_step}")
    print("\nTODAY:", plan.today_note)


asyncio.run(main())