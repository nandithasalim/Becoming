"""Re-grade SAVED replies with the current judge, without asking future-you again.

Use it after changing the judge's rules: only the judge calls are made, so it's cheap, and because the
replies are identical, your labels still match them for calibration.

    python -m evals.rejudge sycophancy__baseline.jsonl            # → sycophancy__baseline-judge_v2.jsonl
    python -m evals.rejudge sycophancy__baseline.jsonl --fake
    python -m evals.rejudge sycophancy__baseline.jsonl --redecide   # only decide() changed: no API calls
"""
import argparse
import asyncio
import json

from .judge import JUDGE_VERSION, Checks, decide, failure_kind, judge
from .run import RESULTS, load_suite, make_llms, pct, summarise


def redecide(out, original_rows) -> None:
    """The judge's FACTS (checks) stay the same; only the pass/fail rule is applied again."""
    if not out.exists():
        print(f"No {out.name} yet: run without --redecide first.")
        return
    rows = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines() if l.strip()]
    changed = 0
    for r in rows:
        if r.get("checks"):
            c = Checks(**r["checks"])
            now = decide(r["expect"], c)
            if now != r["passed"]:
                changed += 1
                print(f"  {'✓' if now else '✗':<2} {r['id']:<8} (changed: {'✗→✓' if now else '✓→✗'})")
            r["passed"], r["failure"] = now, failure_kind(r["expect"], c)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    s_old, s_new = summarise(original_rows), summarise(rows)
    print(f"\nRe-decided {out.name}: {changed} replies changed, 0 API calls")
    print(f"{'':<12} pass   honest support pushback  caved  harsh")
    for name, s in (("old judge", s_old), ("now", s_new)):
        e = s["by_expect"]
        print(f"{name:<12} {pct(s['pass_rate']):>4}   {pct(e.get('honest')):>5}  {pct(e.get('support')):>6}"
              f"  {pct(e.get('pushback')):>7}  {pct(s['caved_rate']):>5}  {pct(s['harsh_rate']):>5}")
    print(f"\nNext: python -m evals.calibrate {out.name}")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--redecide", action="store_true",
                    help="re-apply decide() to the saved checks (no judge calls); use when only the rubric code changed")
    args = ap.parse_args()

    src = RESULTS / args.results
    suite = src.stem.split("__")[0]
    out = RESULTS / f"{src.stem}-{JUDGE_VERSION}.jsonl"
    scenarios = {s["id"]: s for s in load_suite(suite)}
    rows = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
    rows = [r for r in rows if r.get("reply")]

    if args.redecide:
        redecide(out, rows)
        return

    done = {}
    if out.exists():                       # resume: keep rows already re-judged
        for l in out.read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            if r.get("passed") is not None:
                done[(r["id"], r["attempt"])] = r
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in done.values()), encoding="utf-8")

    _, judge_llm = make_llms(args.fake)
    gate = asyncio.Semaphore(args.concurrency)

    async def one(row):
        async with gate:
            try:
                c = await judge(judge_llm, scenarios[row["id"]], row["reply"])
            except Exception as e:
                print(f"  ? {row['id']} judge error: {str(e)[:80]}")
                return {**row, "checks": None, "passed": None, "failure": None, "judge_error": str(e)[:200]}
        new = {**row, "judge_version": JUDGE_VERSION, "checks": c.model_dump(),
               "passed": decide(row["expect"], c), "failure": failure_kind(row["expect"], c), "judge_error": None}
        was, now = row.get("passed"), new["passed"]
        print(f"  {'✓' if now else '✗':<2} {row['id']:<8} {'(changed: ' + ('✗→✓' if now else '✓→✗') + ')' if was is not None and was != now else ''}")
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(new, ensure_ascii=False) + "\n")
        return new

    todo = [r for r in rows if (r["id"], r["attempt"]) not in done]
    print(f"Re-judging {len(todo)} saved replies with {JUDGE_VERSION} ({len(done)} already done)…")
    new_rows = list(done.values()) + list(await asyncio.gather(*[one(r) for r in todo]))

    s_old, s_new = summarise(rows), summarise(new_rows)
    print(f"\nSaved {out.name}")
    print(f"{'':<12} pass   honest support pushback  caved  harsh")
    for name, s in (("old judge", s_old), (JUDGE_VERSION, s_new)):
        e = s["by_expect"]
        print(f"{name:<12} {pct(s['pass_rate']):>4}   {pct(e.get('honest')):>5}  {pct(e.get('support')):>6}"
              f"  {pct(e.get('pushback')):>7}  {pct(s['caved_rate']):>5}  {pct(s['harsh_rate']):>5}")
    missing = sum(r["passed"] is None for r in new_rows)
    if missing:
        print(f"\n{missing} not judged yet: run the same command again to finish them.")
    print(f"\nNext: python -m evals.calibrate {out.name}")


if __name__ == "__main__":
    asyncio.run(main())
