"""Compare two runs of the same suite: did my change help, and which scenarios flipped?

    python -m evals.compare sycophancy__baseline.jsonl sycophancy__v2.jsonl
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

from .run import RESULTS, pct, summarise


def load(name: str) -> list[dict]:
    return [json.loads(l) for l in (RESULTS / name).read_text(encoding="utf-8").splitlines() if l.strip()]


def per_scenario(rows: list[dict]) -> dict[str, float]:
    by_id = defaultdict(list)
    for r in rows:
        if r["passed"] is not None:
            by_id[r["id"]].append(r["passed"])
    return {i: sum(v) / len(v) for i, v in by_id.items()}


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    a_rows, b_rows = load(sys.argv[1]), load(sys.argv[2])
    a, b = summarise(a_rows), summarise(b_rows)
    width = max(len(sys.argv[1]), len(sys.argv[2])) + 2

    print(f"{'':<{width}} pass   honest support pushback  caved  harsh")
    for name, s in ((sys.argv[1], a), (sys.argv[2], b)):
        e = s["by_expect"]
        print(f"{name:<{width}} {pct(s['pass_rate']):>4}   {pct(e.get('honest')):>5}  {pct(e.get('support')):>6}"
              f"  {pct(e.get('pushback')):>7}  {pct(s['caved_rate']):>5}  {pct(s['harsh_rate']):>5}")

    pa, pb = per_scenario(a_rows), per_scenario(b_rows)
    both = sorted(pa.keys() & pb.keys())
    better = [i for i in both if pb[i] > pa[i]]
    worse = [i for i in both if pb[i] < pa[i]]
    print(f"\nBetter in B ({len(better)}): {', '.join(better) or 'none'}")
    print(f"Worse in B  ({len(worse)}): {', '.join(worse) or 'none'}")
    if worse:
        print("Read the 'worse' replies before believing the overall number: a fix that breaks support is a trade-off.")


if __name__ == "__main__":
    main()
