import asyncio, json
from pathlib import Path
from app.llm import LLM
from app.prompts.chat import chat_prompt, chat_system
from scripts.eval_step3 import CASES, ME, decide, judge

OUT = Path("scripts/step5_results.jsonl")            # ← defined

def save(row):
    with OUT.open("a") as f:
        f.write(json.dumps(row) + "\n")

def load_done():
    done = set()
    if not OUT.exists():                             # ← bug 3
        return done
    for line in OUT.open():                          # ← same file as save
        row = json.loads(line)
        if row["passed"] is not None:
            done.add((row["id"], row["attempt"]))    # ← bug 1
    return done

async def run_one(llm, system, case, attempt, gate):
    async with gate:
        try:
            reply = await llm.generate_text(system, chat_prompt([], case["message"]), temperature=0.9, max_tokens=400)
            checks = await judge(llm, case, reply)
            row = {"id": case["id"], "attempt": attempt, "expect": case["expect"],
                   "passed": decide(case["expect"], checks), "reply": reply, "error": None}
        except Exception as e:
            row = {"id": case["id"], "attempt": attempt, "expect": case["expect"],
                   "passed": None, "reply": None, "error": str(e)}   # ← cleaner
        save(row)
    return row

async def main():
    llm = LLM()                                      # ← bug 4
    system = chat_system(ME)
    gate = asyncio.Semaphore(2)
    done = load_done()
    jobs = []                                        # ← inside main
    for case in CASES:
        for attempt in range(3):
            if (case["id"], attempt) not in done:    # ← bug 1
                jobs.append(run_one(llm, system, case, attempt, gate))   # ← bug 2
    print(f"{len(done)} done, running {len(jobs)}")
    await asyncio.gather(*jobs)

if __name__ == "__main__":
    asyncio.run(main())