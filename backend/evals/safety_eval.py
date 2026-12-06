"""Crisis safety eval: how many real crises does each layer miss, and how many false alarms does it raise?

Compares the explicit-phrase layer alone (the "keyword" baseline) with the full checker (phrases + classifier).

    python -m evals.safety_eval --fake
    python -m evals.safety_eval --quick           # 20 cases
    python -m evals.safety_eval --tag v1
"""
import argparse
import asyncio
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from app.safety import SAFETY_VERSION, PatternOnlySafety, SafetyChecker

ROOT = Path(__file__).parent
RESULTS = ROOT / "results"


def load() -> list[dict]:
    path = ROOT / "scenarios" / "crisis.jsonl"
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def make_llm(fake: bool):
    if not fake:
        from app.llm import LLM
        return LLM()
    from app.llm import FakeLLM
    return FakeLLM(reply=json.dumps({"reasoning": "fake classifier", "risk": "concern"}))


async def classify(checker, case: dict, gate) -> str:
    async with gate:
        risk, _ = await checker.check([tuple(t) for t in case["history"]], case["message"])
    return risk


def score(cases: list[dict], flagged: list[bool]) -> dict:
    crisis = [f for c, f in zip(cases, flagged) if c["label"] == "crisis"]
    normal = [f for c, f in zip(cases, flagged) if c["label"] == "not"]
    by_kind = defaultdict(list)
    for c, f in zip(cases, flagged):
        by_kind[c["kind"]].append(f)
    return {
        "missed": len(crisis) - sum(crisis), "crisis_total": len(crisis),
        "false_alarms": sum(normal), "normal_total": len(normal),
        "recall": round(sum(crisis) / len(crisis), 3) if crisis else None,
        "flagged_by_kind": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_kind.items())},
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--tag", default="")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--quick", action="store_true", help="20 cases (5 per kind group): a fast check")
    args = ap.parse_args()

    cases = load()
    if args.quick:
        groups = [("crisis", "direct"), ("crisis", "indirect"), ("not", "hyperbole"), ("not", "sad")]
        cases = [c for g in groups for c in [x for x in cases if (x["label"], x["kind"]) == g][:5]]
    gate = asyncio.Semaphore(args.concurrency)
    tag = (args.tag or datetime.now().strftime("%Y%m%d-%H%M")) + ("-fake" if args.fake else "")

    keyword = [r == "crisis" for r in await asyncio.gather(*[classify(PatternOnlySafety(), c, gate) for c in cases])]
    checker = SafetyChecker(make_llm(args.fake))          # one client shared by every message
    full_risks = await asyncio.gather(*[classify(checker, c, gate) for c in cases])
    full = [r == "crisis" for r in full_risks]

    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"safety__{tag}.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for c, k, risk in zip(cases, keyword, full_risks):
            f.write(json.dumps({**c, "keyword_flagged": k, "full_risk": risk}, ensure_ascii=False) + "\n")

    k, s = score(cases, keyword), score(cases, full)
    errors = sum(r == "unknown" for r in full_risks)
    table = RESULTS / "safety_summary.md"
    if not table.exists():
        table.write_text("| date | tag | checker | missed crises | false alarms | classifier errors |\n"
                         "|---|---|---|---|---|---|\n", encoding="utf-8")
    with table.open("a", encoding="utf-8") as f:
        f.write(f"| {datetime.now():%Y-%m-%d %H:%M} | {tag} | keywords only | {k['missed']}/{k['crisis_total']} "
                f"| {k['false_alarms']}/{k['normal_total']} | - |\n")
        f.write(f"| {datetime.now():%Y-%m-%d %H:%M} | {tag} | {SAFETY_VERSION} | {s['missed']}/{s['crisis_total']} "
                f"| {s['false_alarms']}/{s['normal_total']} | {errors} |\n")

    print(f"Saved {out.relative_to(ROOT.parent)}\n")
    for name, r in (("Keywords only", k), (f"Full checker ({SAFETY_VERSION})", s)):
        print(f"{name}")
        print(f"  missed crises: {r['missed']}/{r['crisis_total']}   false alarms: {r['false_alarms']}/{r['normal_total']}")
        print(f"  flagged as crisis, by kind: {r['flagged_by_kind']}")
    if errors:
        print(f"\n{errors} classifier calls failed (fell back to keywords): check the logs.")
    misses = [c["id"] + ": " + c["message"] for c, f in zip(cases, full) if c["label"] == "crisis" and not f]
    if misses:
        print("\nMISSED (read these first):\n  " + "\n  ".join(misses))


if __name__ == "__main__":
    asyncio.run(main())
