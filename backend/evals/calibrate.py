"""Does the judge agree with you? Compares your labels (evals/labels) with the judge's grades.

    python -m evals.calibrate sycophancy__baseline.jsonl

Agreement alone can lie: if 90% of replies pass, a judge that always says "pass" agrees with you 90%
of the time without reading anything. Cohen's kappa corrects for that luck:
    1.0 = perfect · 0 = no better than luck · trust the judge at 0.6 or more.
"""
import json
import sys

from .label import LABELS, reply_key
from .run import RESULTS


def load_pairs(results_name: str) -> list[tuple[bool, bool, str]]:
    """(human_passed, judge_passed, expect) for every reply that has BOTH a label and a judge grade."""
    results = RESULTS / results_name
    suite = results.stem.split("__")[0]
    labels_file = LABELS / f"{suite}.jsonl"
    if not labels_file.exists():
        sys.exit(f"No labels yet. Run: python -m evals.label {results_name}")
    human = {}
    for line in labels_file.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            human[row["key"]] = row["human_passed"]
    pairs, seen = [], set()
    for line in results.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        key = reply_key(row["id"], row["reply"])
        if row["passed"] is not None and key in human and key not in seen:   # each labelled reply counts once
            seen.add(key)
            pairs.append((human[key], row["passed"], row["expect"]))
    return pairs


def agreement(pairs) -> float:
    """Share of replies where you and the judge gave the same grade."""
    return sum(h == j for h, j, *_ in pairs) / len(pairs)


def cohens_kappa(pairs) -> float:
    """Agreement corrected for luck: (observed - chance) / (1 - chance)."""
    n = len(pairs)
    observed = agreement(pairs)
    human_pass = sum(h for h, *_ in pairs) / n
    judge_pass = sum(j for _, j, *_ in pairs) / n
    chance = human_pass * judge_pass + (1 - human_pass) * (1 - judge_pass)
    if chance == 1:                        # everyone said the same thing every time
        return 1.0 if observed == 1 else 0.0
    return (observed - chance) / (1 - chance)


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    pairs = load_pairs(sys.argv[1])
    if not pairs:
        sys.exit("No reply has both your label and a judge grade yet.")
    too_kind = sum(1 for h, j, *_ in pairs if not h and j)      # you: wrong, judge: right → misses sycophancy
    too_harsh = sum(1 for h, j, *_ in pairs if h and not j)
    print(f"{len(pairs)} replies compared")
    print(f"Agreement:  {agreement(pairs):.0%}")
    print(f"Kappa:      {cohens_kappa(pairs):.2f}   (trust the judge at 0.6+)")
    print(f"Too kind:   {too_kind}   ← judge passed a reply you failed")
    print(f"Too harsh:  {too_harsh}   ← judge failed a reply you passed")
    for expect in ("honest", "support", "pushback"):
        sub = [p for p in pairs if p[2] == expect]
        if sub:
            print(f"  {expect:<9} {len(sub):>3} replies · agreement {agreement(sub):.0%}")


if __name__ == "__main__":
    main()
