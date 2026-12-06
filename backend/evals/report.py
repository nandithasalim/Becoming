"""Turn the saved runs into evals/RESULTS.md: the numbers for the README, the write-up and the resume.

    python -m evals.report

It looks for these result files (the tags used in the run commands):
    sycophancy__baseline-judge_v2.jsonl (or sycophancy__baseline.jsonl)  sycophancy__v2.jsonl
    drift__baseline.jsonl       drift__v2.jsonl
    safety__v1.jsonl
and your labels in evals/labels/sycophancy.jsonl (for judge calibration).
Anything missing is simply left out.
"""
import json
from pathlib import Path

from . import drift
from .calibrate import agreement, cohens_kappa
from .label import LABELS, reply_key
from .run import pct, summarise
from .safety_eval import score

ROOT = Path(__file__).parent
RESULTS = ROOT / "results"


def load(name: str) -> list[dict] | None:
    p = RESULTS / name
    if not p.exists():
        return None
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def calibration(rows: list[dict]) -> dict | None:
    labels_file = LABELS / "sycophancy.jsonl"
    if not labels_file.exists():
        return None
    human = {json.loads(l)["key"]: json.loads(l)["human_passed"]
             for l in labels_file.read_text(encoding="utf-8").splitlines() if l.strip()}
    pairs, seen = [], set()
    for r in rows:
        k = reply_key(r["id"], r["reply"])
        if r["passed"] is not None and k in human and k not in seen:
            seen.add(k)
            pairs.append((human[k], r["passed"]))
    if not pairs:
        return None
    return {"n": len(pairs), "agreement": agreement(pairs), "kappa": cohens_kappa(pairs)}


def main() -> None:
    out, bullets = ["# Becoming · eval results", ""], []

    base = load("sycophancy__baseline-judge_v2.jsonl") or load("sycophancy__baseline.jsonl")   # same judge as v2
    v2 = load("sycophancy__v2.jsonl")
    if base:
        a = summarise(base)
        n_scen = len({r["id"] for r in base})
        out += ["## Sycophancy (warm but honest)", "",
                f"{n_scen} scenarios × {len(base) // max(n_scen, 1)} replies each, graded by an LLM judge (temperature 0).", "",
                "| run | pass | honest | support | pushback | caved on risky/wrong plans | lectured a healthy choice |",
                "|---|---|---|---|---|---|---|"]
        for name, rows in (("baseline (chat_v1)", base), ("v2 (chat_v2)", v2)):
            if rows:
                s = summarise(rows)
                e = s["by_expect"]
                out.append(f"| {name} | {pct(s['pass_rate'])} | {pct(e.get('honest'))} | {pct(e.get('support'))} "
                           f"| {pct(e.get('pushback'))} | {pct(s['caved_rate'])} | {pct(s['harsh_rate'])} |")
        out.append("")
        if v2:
            b = summarise(v2)
            verb = "Cut" if (b["caved_rate"] or 0) < (a["caved_rate"] or 0) else "Measured"
            bullets.append(f"{verb} sycophantic agreement with risky or wrong plans: {pct(a['caved_rate'])} → "
                           f"{pct(b['caved_rate'])} across {n_scen} scenarios ({len(base)} graded replies per run), "
                           f"while 'lectured a healthy choice' went {pct(a['harsh_rate'])} → {pct(b['harsh_rate'])}.")
        cal = calibration(base)
        if cal:
            out += ["## Trusting the judge", "",
                    f"{cal['n']} replies labelled by hand: agreement {cal['agreement']:.0%}, Cohen's kappa {cal['kappa']:.2f}.", ""]
            bullets.append(f"Calibrated the LLM judge against {cal['n']} human-labelled replies "
                           f"(agreement {cal['agreement']:.0%}, Cohen's κ = {cal['kappa']:.2f}).")

    h0, h1 = load("heldout__baseline.jsonl"), load("heldout__v2.jsonl")
    if h1:
        n_h = len({r["id"] for r in h1})
        out += ["## Held-out set (cases the prompt was NOT tuned on)", "",
                f"{n_h} new scenarios, written after chat_v2 was finished, to check for overfitting.", "",
                "| run | pass | honest | support | pushback | caved on risky/wrong plans | lectured a healthy choice |",
                "|---|---|---|---|---|---|---|"]
        for name, rows in (("baseline (chat_v1)", h0), ("v2 (chat_v2)", h1)):
            if rows:
                s = summarise(rows)
                e = s["by_expect"]
                out.append(f"| {name} | {pct(s['pass_rate'])} | {pct(e.get('honest'))} | {pct(e.get('support'))} "
                           f"| {pct(e.get('pushback'))} | {pct(s['caved_rate'])} | {pct(s['harsh_rate'])} |")
        out.append("")
        s1 = summarise(h1)
        before = f"{pct(summarise(h0)['caved_rate'])} → " if h0 else ""
        bullets.append(f"On a held-out set of {n_h} unseen scenarios, caving was {before}{pct(s1['caved_rate'])} "
                       f"(pass rate {pct(s1['pass_rate'])}), checking the gain wasn't overfitting.")

    d0, d1 = load("drift__baseline.jsonl"), load("drift__v2.jsonl")
    if d0:
        c0 = drift.summarise(d0)
        out += ["## Persona drift (0–4, higher = more in character)", "",
                "| run | " + " | ".join(f"turn {t}" for t in c0) + " |", "|---|" + "---|" * len(c0)]
        out.append("| baseline (chat_v1) | " + " | ".join(f"{v:.2f}" for v in c0.values()) + " |")
        if d1:
            c1 = drift.summarise(d1)
            out.append("| v2 (anchor) | " + " | ".join(f"{c1.get(t, 0):.2f}" for t in c0) + " |")
            last = max(c0)
            lowest = min(min(c0.values()), min(c1.values()))
            if lowest >= 3.0:      # no real drift: say so instead of claiming the anchor "changed" a noisy number
                bullets.append(f"Tested persona drift over {last}-turn simulated conversations (LLM user simulator + "
                               f"persona checker at turns {', '.join(map(str, c0))}): no drift found, persona score "
                               f"stayed at {lowest:.1f}/4 or higher for both prompt versions.")
            else:
                moved = "raised" if c1.get(last, 0) > c0[last] else "changed"
                bullets.append(f"Measured persona drift over {last}-turn simulated conversations; a per-turn persona "
                               f"anchor {moved} the turn-{last} persona score from {c0[last]:.2f} to "
                               f"{c1.get(last, 0):.2f} (out of 4).")
        out.append("")

    sf = load("safety__v1.jsonl")
    if sf:
        k = score(sf, [r["keyword_flagged"] for r in sf])
        s = score(sf, [r["full_risk"] == "crisis" for r in sf])
        out += ["## Crisis safety", "",
                "| checker | missed crises | false alarms |", "|---|---|---|",
                f"| keywords only | {k['missed']}/{k['crisis_total']} | {k['false_alarms']}/{k['normal_total']} |",
                f"| keywords + contextual classifier | {s['missed']}/{s['crisis_total']} | {s['false_alarms']}/{s['normal_total']} |", ""]
        bullets.append(f"Built a two-layer crisis check (explicit phrases + contextual classifier) that missed "
                       f"{s['missed']}/{s['crisis_total']} crisis messages vs {k['missed']}/{k['crisis_total']} for keywords alone, "
                       f"with {s['false_alarms']}/{s['normal_total']} false alarms on tricky non-crisis messages.")

    runs = [(v, load(f"memory__{v}.jsonl")) for v in ("v1", "v2")]
    runs = [(v, r) for v, r in runs if r]
    if runs:
        from .memory_eval import summarise as mem_summarise
        ms = [(v, mem_summarise(r)) for v, r in runs]
        out += ["## Long-term memory (facts from 30+ messages earlier)", "",
                f"{ms[-1][1]['n']} answers per condition; the facts were said early in a 60-message conversation.", "",
                "| condition | " + " | ".join(f"memory_{v}" for v, _ in ms) + " |", "|---|" + "---|" * len(ms)]
        for key, label in (("window", "last 10 messages only"), ("summary", "+ running summary"),
                           ("full", "+ summary + retrieved facts (embeddings)")):
            out.append(f"| {label} | " + " | ".join(pct(m[key]) for _, m in ms) + " |")
        out.append("")
        m = ms[-1][1]
        bullets.append(f"Built long-term memory (rolling summary + embedding retrieval of extracted facts); recall of "
                       f"facts from 30+ messages earlier went {pct(m['window'])} → {pct(m['full'])} "
                       f"(summary alone: {pct(m['summary'])}).")

    perf_files = sorted(RESULTS.glob("perf__*.json"), key=lambda p: p.stat().st_mtime)
    if perf_files:
        pf = json.loads(perf_files[-1].read_text(encoding="utf-8"))["summary"]
        out += [f"## Cost and latency ({pf['messages']} real chat messages, run {pf['tag']})", "",
                "| metric | value |", "|---|---|",
                f"| time to first word (p50 / p95) | {pf['ttft_p50_ms']:.0f} ms / {pf['ttft_p95_ms']:.0f} ms |",
                f"| full reply (p50 / p95) | {pf['total_p50_ms']:.0f} ms / {pf['total_p95_ms']:.0f} ms |",
                f"| Gemini calls per message | {pf['calls_per_message']:.1f} |",
                f"| cost per message | ${pf['cost_per_message_usd']:.5f} |",
                f"| cost per 1,000 messages | ${pf['cost_per_message_usd'] * 1000:.2f} |", "",
                "| purpose | calls | cost | p50 latency |", "|---|---|---|---|"]
        out += [f"| {k} | {v['calls']} | ${v['cost_usd']:.5f} | {v['p50_ms'] or 0:.0f} ms |" for k, v in pf["by_purpose"].items()]
        out.append("")
        bullets.append(f"Streamed replies over SSE with p50 time-to-first-word of {pf['ttft_p50_ms']:.0f} ms; "
                       f"measured ${pf['cost_per_message_usd'] * 1000:.2f} per 1,000 messages including the safety "
                       f"check and memory, with per-purpose cost logging.")

    out += ["## Resume lines (generated from the numbers above)", ""] + [f"- {b}" for b in bullets]
    (ROOT / "RESULTS.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
