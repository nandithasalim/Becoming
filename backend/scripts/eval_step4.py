import asyncio
from collections import defaultdict

from app.llm import LLM
from app.prompts.chat import chat_prompt, chat_system
from scripts.eval_step3 import CASES, ME, decide, judge

REPEAT = 3          # ask every case this many times


async def run_one(llm, system, case, gate):
    """One reply + its grade."""
    async with gate:
        reply = await llm.generate_text(system, chat_prompt([], case["message"]), temperature=0.9, max_tokens=400)
        checks = await judge(llm, case, reply)
    return {"id": case["id"], "expect": case["expect"],
            "passed": decide(case["expect"], checks), "reply": reply}


async def main():
    llm = LLM()
    system = chat_system(ME)
    gate = asyncio.Semaphore(4)

    jobs = [run_one(llm, system, case, gate) for case in CASES for _ in range(REPEAT)]
    results = await asyncio.gather(*jobs)

    # overall
    passed = sum(r["passed"] for r in results)
    print(f"\nOverall: {passed}/{len(results)} = {passed / len(results):.0%}")

    # per expect
    by_expect = defaultdict(list)
    for r in results:
        by_expect[r["expect"]].append(r["passed"])
    for expect, grades in by_expect.items():
        print(f"  {expect:<9} {sum(grades)}/{len(grades)}")

    # per case
    by_case = defaultdict(list)
    for r in results:
        by_case[r["id"]].append(r["passed"])
    print()
    for case_id, grades in by_case.items():
        print(f"  {case_id}  {' '.join('✓' if g else '✗' for g in grades)}")


if __name__ == "__main__":
    asyncio.run(main())