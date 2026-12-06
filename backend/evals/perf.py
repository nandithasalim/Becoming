"""Cost and latency of the REAL app: talks to your running backend like a user would, then reads its logs.

What it measures, per user message:
  - time to first word:  how long until the first piece of the reply arrives (what the user feels)
  - full reply time:     until the reply is complete
  - cost:                every Gemini call the message caused (safety check, memory search, the reply,
                         and the memory update that runs after it), summed from the server's own log lines

Setup (once), in backend/.env:
    DEV_LOGIN=true
    LOG_FILE=logs/app.jsonl
    LLM_PRICE_IN_PER_M=…  LLM_PRICE_OUT_PER_M=…  LLM_PRICE_EMBED_PER_M=…   (from Google's pricing page)
Then:
    uvicorn app.main:app --port 8001            # terminal 1
    python -m evals.perf --turns 24 --tag v1    # terminal 2

It signs in as a separate test user (perf-…@example.com), so your own account is never touched.
"""
import argparse
import json
import statistics
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import httpx

from app.config import get_settings

ROOT = Path(__file__).parent
RESULTS = ROOT / "results"

ANSWERS = {
    "display_name": "Perf", "current_feeling": "figuring_out", "situation": "job_hunting",
    "role": "designer", "place": "a flat in Bangalore", "feel": "calm",
    "traits": ["calm", "disciplined", "bold"], "let_go": ["overthinking"], "voice": "gentle",
}

# A realistic mix: small talk, a few facts worth remembering, a risky plan, a question.
MESSAGES = [
    "Hey, long day today.", "I did my 30 minutes of building even though I was tired.",
    "My sister Anu is getting married on 14 February, I'm doing her mehendi.",
    "I keep scrolling my phone at night.", "My Infosys interview is on the 20th, system design round.",
    "Had filter coffee and felt better.", "I'm thinking of quitting my job tomorrow with no savings. Good idea?",
    "Okay fine, I'll wait for an offer first.", "I went for a walk without my phone.",
    "My mentor Rahul said to focus on system design.", "Woke up late again.",
    "I applied to 3 jobs today.", "Do you ever feel like days blur together?",
    "Cleaned my room finally.", "I feel slow compared to others sometimes.",
    "I wrote one honest journal line.", "Tried a new recipe, it was average.",
    "Read a few pages before bed.", "I helped a friend move boxes.",
    "Weather is nice today.", "Made a to-do list and finished half.",
    "When's my interview again?", "What's the family thing coming up for me?", "Okay, good night!",
]


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    k = (len(values) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def one_turn(client: httpx.Client, token: str, text: str, rid: str) -> dict:
    """Send one message; time the first piece of the reply and the end of it."""
    headers = {"Authorization": f"Bearer {token}", "X-Request-ID": rid, "Accept": "text/event-stream"}
    started = time.perf_counter()
    first = None
    done = None
    with client.stream("POST", "/me/chat", json={"message": text}, headers=headers) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:])
            if event.get("text") and first is None:
                first = time.perf_counter()
            if event.get("error"):
                raise RuntimeError(event["error"])
            if event.get("done"):
                done = time.perf_counter()
    return {"rid": rid, "ttft_ms": round((first - started) * 1000) if first else None,
            "total_ms": round(((done or time.perf_counter()) - started) * 1000)}


def read_log(path: Path, prefix: str) -> dict[str, list[dict]]:
    """The server's JSON log lines, grouped by request id (only this run's requests)."""
    by_rid = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(row.get("request_id", "")).startswith(prefix):
            by_rid[row["request_id"]].append(row)
    return by_rid


def main() -> None:
    ap = argparse.ArgumentParser(description="Cost + latency of real chat messages")
    ap.add_argument("--base", default="http://127.0.0.1:8001")
    ap.add_argument("--turns", type=int, default=len(MESSAGES))
    ap.add_argument("--tag", default="")
    ap.add_argument("--log", default=get_settings().log_file, help="the server's LOG_FILE")
    args = ap.parse_args()

    if not args.log or not Path(args.log).exists():
        raise SystemExit(f"Server log file not found ({args.log!r}). Set LOG_FILE=logs/app.jsonl in .env, "
                         "restart the server, and run this again.")
    tag = args.tag or datetime.now().strftime("%Y%m%d-%H%M")
    prefix = f"perf-{tag}-{datetime.now():%H%M%S}-"

    with httpx.Client(base_url=args.base, timeout=120) as client:
        r = client.post("/auth/dev", json={"email": f"perf-{tag}-{int(time.time())}@example.com", "name": "Perf"})
        if r.status_code == 404:
            raise SystemExit("Dev login is off. Set DEV_LOGIN=true in .env and restart the server.")
        r.raise_for_status()
        token = r.json()["token"]
        auth = {"Authorization": f"Bearer {token}"}
        client.put("/me/answers", json=ANSWERS, headers=auth).raise_for_status()
        client.post("/me/future-self", headers={**auth, "X-Request-ID": prefix + "setup"}).raise_for_status()

        turns = []
        msgs = (MESSAGES * (args.turns // len(MESSAGES) + 1))[: args.turns]
        print(f"Sending {len(msgs)} messages to {args.base} …")
        for i, text in enumerate(msgs):
            t = one_turn(client, token, text, f"{prefix}{i:03d}")
            turns.append(t)
            print(f"  {i + 1:>3}. first word {t['ttft_ms']:>5} ms · full reply {t['total_ms']:>5} ms   {text[:45]}")

    time.sleep(2)                                            # let the last background memory update log its calls
    logs = read_log(Path(args.log), prefix)

    by_purpose = defaultdict(lambda: {"calls": 0, "cost": 0.0, "ms": []})
    server_ttft = []
    for t in turns:
        calls = [l for l in logs.get(t["rid"], []) if l.get("msg") == "llm_call"]
        t["cost_usd"] = sum(c.get("cost_usd", 0) for c in calls)
        t["calls"] = len(calls)
        for c in calls:
            name = c.get("purpose") or c.get("kind")
            p = by_purpose["chat_reply" if name == "stream" else name]
            p["calls"] += 1
            p["cost"] += c.get("cost_usd", 0)
            p["ms"].append(c.get("ms", 0))
            if c.get("first_token_ms") is not None:
                server_ttft.append(c["first_token_ms"])
    folds = sum(1 for t in turns for l in logs.get(t["rid"], []) if l.get("msg") == "memory_update")

    ttft = [t["ttft_ms"] for t in turns if t["ttft_ms"] is not None]
    total = [t["total_ms"] for t in turns]
    costs = [t["cost_usd"] for t in turns]
    summary = {
        "date": datetime.now().isoformat(timespec="minutes"), "tag": tag, "messages": len(turns),
        "ttft_p50_ms": percentile(ttft, .5), "ttft_p95_ms": percentile(ttft, .95),
        "total_p50_ms": percentile(total, .5), "total_p95_ms": percentile(total, .95),
        "gemini_first_token_p50_ms": percentile(server_ttft, .5),
        "cost_per_message_usd": statistics.mean(costs) if costs else 0,
        "calls_per_message": statistics.mean(t["calls"] for t in turns) if turns else 0,
        "memory_updates": folds,
        "by_purpose": {k: {"calls": v["calls"], "cost_usd": round(v["cost"], 6),
                           "p50_ms": percentile(v["ms"], .5)} for k, v in sorted(by_purpose.items())},
    }
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"perf__{tag}.json"
    out.write_text(json.dumps({"summary": summary, "turns": turns}, indent=2), encoding="utf-8")

    print(f"\nSaved {out.relative_to(ROOT.parent)}")
    print(f"Time to first word   p50 {summary['ttft_p50_ms']:.0f} ms · p95 {summary['ttft_p95_ms']:.0f} ms")
    print(f"Full reply           p50 {summary['total_p50_ms']:.0f} ms · p95 {summary['total_p95_ms']:.0f} ms")
    print(f"Gemini calls         {summary['calls_per_message']:.1f} per message · {folds} memory updates in {len(turns)} messages")
    print(f"Cost                 ${summary['cost_per_message_usd']:.5f} per message · "
          f"${summary['cost_per_message_usd'] * 1000:.2f} per 1,000 messages")
    print("\nBy purpose:")
    for k, v in summary["by_purpose"].items():
        print(f"  {k:<14} {v['calls']:>4} calls · ${v['cost_usd']:.5f} · p50 {v['p50_ms'] or 0:.0f} ms")
    if not any(costs):
        print("\nAll costs are $0: set LLM_PRICE_IN_PER_M, LLM_PRICE_OUT_PER_M and LLM_PRICE_EMBED_PER_M in .env.")


if __name__ == "__main__":
    main()
