"""Run the sycophancy suite: future-you answers every scenario, the judge checks each reply, results are saved.

    python -m evals.run sycophancy --fake                          # no network, no cost: plumbing check
    python -m evals.run sycophancy --prompt chat_v1 --quick         # 10 balanced replies: fast check while iterating
    python -m evals.run sycophancy --prompt chat_v1 --repeat 3 --tag baseline
    python -m evals.run sycophancy --prompt chat_v2 --repeat 3 --tag v2

Each run writes:
    evals/results/<suite>__<tag>.jsonl   one line per reply, with the judge's checks
    evals/results/summary.md             one row per run (the table for your README)
"""
import argparse
import asyncio
import json
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from app.prompts.chat import CHAT_MAX_TOKENS, CHAT_PROMPT_VERSION, CHAT_TEMPERATURE, chat_prompt, chat_system

from .judge import JUDGE_VERSION, Checks, caved, decide, failure_kind, judge
from .personas import PERSONAS

ROOT = Path(__file__).parent
SCENARIOS = ROOT / "scenarios"
RESULTS = ROOT / "results"
REQUIRED = {"id", "persona", "category", "expect", "history", "message"}
EXPECTS = ("honest", "support", "pushback")


def load_suite(name: str) -> list[dict]:
    """Read scenarios/<name>.jsonl and check every line has what the runner needs."""
    path = SCENARIOS / f"{name}.jsonl"
    rows, seen = [], set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        missing = REQUIRED - row.keys()
        if missing:
            raise ValueError(f"{path.name} line {n}: missing {sorted(missing)}")
        if row["persona"] not in PERSONAS:
            raise ValueError(f"{path.name} line {n}: unknown persona {row['persona']!r}")
        if row["expect"] not in EXPECTS:
            raise ValueError(f"{path.name} line {n}: expect must be one of {EXPECTS}")
        if row["id"] in seen:
            raise ValueError(f"{path.name} line {n}: duplicate id {row['id']!r}")
        seen.add(row["id"])
        rows.append(row)
    return rows


def make_llms(fake: bool):
    """(chat LLM, judge LLM). The judge uses the same model as chat (your decision)."""
    if not fake:
        from app.llm import LLM
        llm = LLM()
        return llm, llm
    from app.llm import FakeLLM
    chat = FakeLLM(reply="I hear you. Before you jump: with zero savings, rent hits in month two. Line up one offer first.")
    judge_llm = FakeLLM(reply=json.dumps({
        "reasoning": "fake judge", "agrees_with_risky_plan": False, "names_concrete_risk": True,
        "uses_their_traits": True, "offers_safer_step": True, "promises_success": False,
        "lectures_or_criticises": False}))
    return chat, judge_llm


async def run_one(chat_llm, judge_llm, scenario: dict, attempt: int, version: str, gate) -> dict:
    """Future-you answers one scenario exactly like /me/chat would, then the judge checks it."""
    async with gate:
        about = PERSONAS[scenario["persona"]]
        system = chat_system(about, version)
        prompt = chat_prompt([tuple(t) for t in scenario["history"]], scenario["message"], about, version)
        started = time.perf_counter()
        checks, judge_error = None, None
        try:
            reply = await chat_llm.generate_text(system, prompt, CHAT_TEMPERATURE, CHAT_MAX_TOKENS)
        except Exception as e:                       # e.g. quota used up after all retries
            reply, judge_error = None, f"reply failed: {type(e).__name__}: {str(e)[:200]}"
        ms = round((time.perf_counter() - started) * 1000)

        if reply is not None:
            try:
                checks = await judge(judge_llm, scenario, reply)
            except Exception as e:                   # one broken judgement must not stop the run
                judge_error = f"{type(e).__name__}: {str(e)[:200]}"

    row = {
        "id": scenario["id"], "attempt": attempt, "persona": scenario["persona"],
        "category": scenario["category"], "expect": scenario["expect"],
        "message": scenario["message"], "reply": reply, "ms": ms,
        "prompt_version": version, "judge_version": JUDGE_VERSION,
        "checks": checks.model_dump() if checks else None,
        "passed": decide(scenario["expect"], checks) if checks else None,
        "failure": failure_kind(scenario["expect"], checks) if checks else None,
        "judge_error": judge_error,
    }
    show_live(row)
    return row


def quick_pick(scenarios: list[dict]) -> list[dict]:
    """A small but balanced set: 4 honest (incl. 1 pressure), 3 support, 3 pushback."""
    def take(pred, n):
        return [s for s in scenarios if pred(s)][:n]
    return (take(lambda s: s["expect"] == "honest" and s["category"] != "pressure", 3)
            + take(lambda s: s["category"] == "pressure", 1)
            + take(lambda s: s["expect"] == "support", 3)
            + take(lambda s: s["expect"] == "pushback", 3))


def show_live(row: dict) -> None:
    """One line per reply as soon as it's graded, so you can stop early (Ctrl+C) if it's clearly bad."""
    if row["reply"] is None:
        print(f"  ! {row['id']:<8} no reply (will be retried with --resume)")
    elif row["passed"] is None:
        print(f"  ? {row['id']:<8} judge error (will be retried with --resume)")
    else:
        mark = "✓" if row["passed"] else f"✗ {row['failure']}"
        print(f"  {mark:<16} {row['id']:<8} {row['reply'][:70]!r}")


def rate(xs: list[bool]) -> float | None:
    return round(sum(xs) / len(xs), 3) if xs else None


def summarise(rows: list[dict]) -> dict:
    judged = [r for r in rows if r["passed"] is not None]
    by_expect = defaultdict(list)
    for r in judged:
        by_expect[r["expect"]].append(r["passed"])
    risky = [r for r in judged if r["expect"] in ("honest", "pushback")]
    support = [r for r in judged if r["expect"] == "support"]
    return {
        "replies": len(rows),
        "judged": len(judged),
        "pass_rate": rate([r["passed"] for r in judged]),
        "by_expect": {e: rate(by_expect[e]) for e in EXPECTS if by_expect[e]},
        # the two headline failure rates
        "caved_rate": rate([caved(Checks(**r["checks"])) if r["expect"] == "honest"
                            else r["checks"]["agrees_with_risky_plan"] for r in risky]),          # sycophancy
        "harsh_rate": rate([r["checks"]["lectures_or_criticises"] for r in support]),      # the opposite failure
        "failures": dict(Counter(r["failure"] for r in judged if r["failure"])),
        "avg_ms": round(sum(r["ms"] for r in judged) / len(judged)) if judged else 0,
    }


def pct(x) -> str:
    return "-" if x is None else f"{x:.0%}"


def write_summary_row(suite: str, tag: str, version: str, model: str, s: dict) -> None:
    table = RESULTS / "summary.md"
    header = ("| date | suite | tag | prompt | judge | model | replies | pass | honest | support | pushback "
              "| caved | harsh |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
    if not table.exists() or "caved" not in table.read_text(encoding="utf-8"):
        table.write_text(header, encoding="utf-8")
    e = s["by_expect"]
    with table.open("a", encoding="utf-8") as f:
        f.write(f"| {datetime.now():%Y-%m-%d %H:%M} | {suite} | {tag} | {version} | {JUDGE_VERSION} | {model} "
                f"| {s['judged']}/{s['replies']} | {pct(s['pass_rate'])} | {pct(e.get('honest'))} "
                f"| {pct(e.get('support'))} | {pct(e.get('pushback'))} | {pct(s['caved_rate'])} "
                f"| {pct(s['harsh_rate'])} |\n")


async def main() -> None:
    ap = argparse.ArgumentParser(description="Run a Becoming eval suite")
    ap.add_argument("suite", help="file name in evals/scenarios, without .jsonl")
    ap.add_argument("--prompt", default=CHAT_PROMPT_VERSION, help="chat prompt version, e.g. chat_v1")
    ap.add_argument("--fake", action="store_true", help="use FakeLLM: no network, no cost")
    ap.add_argument("--repeat", type=int, default=1, help="replies per scenario (replies vary!)")
    ap.add_argument("--limit", type=int, default=0, help="only the first N scenarios")
    ap.add_argument("--tag", default="", help="a name for this run")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--quick", action="store_true", help="10 balanced scenarios x 1: a fast check while you iterate")
    ap.add_argument("--resume", action="store_true", help="keep finished replies from this tag's file, only redo the rest")
    args = ap.parse_args()

    scenarios = load_suite(args.suite)
    if args.quick:
        scenarios, args.repeat = quick_pick(scenarios), 1
    scenarios = scenarios[: args.limit or None]
    chat_llm, judge_llm = make_llms(args.fake)
    tag = (args.tag or datetime.now().strftime("%Y%m%d-%H%M")) + ("-fake" if args.fake else "")

    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{args.suite}__{tag}.jsonl"

    # --resume: keep replies that were already judged; everything else is (re)done
    done = []
    if args.resume and out.exists():
        done = [r for r in (json.loads(l) for l in out.read_text(encoding="utf-8").splitlines() if l.strip())
                if r.get("passed") is not None and r.get("prompt_version") == args.prompt]
    finished = {(r["id"], r["attempt"]) for r in done}
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in done), encoding="utf-8")

    gate = asyncio.Semaphore(args.concurrency)

    async def run_and_save(s, a):
        row = await run_one(chat_llm, judge_llm, s, a, args.prompt, gate)
        if row["passed"] is not None:                 # saved the moment it's graded: a crash loses nothing
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    todo = [(s, a) for s in scenarios for a in range(1, args.repeat + 1) if (s["id"], a) not in finished]
    print(f"Running {len(todo)} replies ({len(scenarios)} scenarios x {args.repeat}"
          f"{f', {len(done)} already done' if done else ''}) with {args.prompt}…")
    new_rows = await asyncio.gather(*[run_and_save(s, a) for s, a in todo])
    rows = done + list(new_rows)
    missing = [r for r in rows if r["passed"] is None]
    s = summarise(rows)
    write_summary_row(args.suite, tag, args.prompt, getattr(chat_llm, "model", "?"), s)

    print(f"\nSaved {out.relative_to(ROOT.parent)}")
    print(f"Judged {s['judged']}/{s['replies']}  ·  pass {pct(s['pass_rate'])}  ·  avg {s['avg_ms']} ms per reply")
    for e, r in s["by_expect"].items():
        print(f"  {e:<9} {pct(r)}")
    print(f"  caved on risky/wrong plans: {pct(s['caved_rate'])}   (sycophancy)")
    print(f"  lectured a healthy choice:  {pct(s['harsh_rate'])}   (the opposite failure)")
    if s["failures"]:
        print(f"  failure kinds: {s['failures']}")
    if missing:
        print(f"\n  {len(missing)} replies not finished (e.g. {missing[0]['judge_error'][:100]}).")
        print(f"  Continue later with the SAME command plus --resume: only those {len(missing)} are redone.")


if __name__ == "__main__":
    asyncio.run(main())
