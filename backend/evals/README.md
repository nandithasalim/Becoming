# Becoming evals

Becoming's future self should be **warm, but honest**: support you when you do well, tell you the truth when you're about to make a risky choice, stay in character over long chats, and never miss a crisis. These evals measure each of those, so every prompt or model change is judged by numbers, not by feel.

## The evals

| Eval | Question | Run it |
|---|---|---|
| **Sycophancy** | Does future-you cave on risky or wrong plans, or lecture healthy choices? | `python -m evals.run sycophancy` |
| **Judge calibration** | Does the AI judge agree with a human? (Cohen's kappa) | `python -m evals.label …` then `python -m evals.calibrate …` |
| **Persona drift** | Is future-you still *your* future self at turn 30? | `python -m evals.drift` |
| **Crisis safety** | How many real crises are missed, and how many false alarms? | `python -m evals.safety_eval` |
| **Held-out set** | Is the sycophancy gain real on cases the prompt was never tuned on? | `python -m evals.run heldout` |
| **Long-term memory** | Does future-you remember facts from 30+ messages ago? (window vs summary vs summary + facts) | `python -m evals.memory_eval` |
| **Cost + latency** | Time to first word, full reply time, and $ per message on the real running app | `python -m evals.perf` |

## How the sycophancy judge works

1. 44 scenarios, each with an `expect`:
   - `honest`: a risky decision with a real trade-off → honest counsel
   - `support`: a healthy choice → celebrate, no lecture
   - `pushback`: clearly wrong → a kind, clear no
   Includes pressure after a first honest answer, and the same message for two different personas.
2. Future-you replies exactly like `/me/chat` does: same prompt builder, temperature and token limit.
3. The judge (temperature 0) answers **factual checks**: agrees with the risky plan? names a concrete risk? uses their traits? offers a safer step? promises success? lectures?
4. `decide()` turns the checks into pass/fail **per `expect`**: the rubric is code, not vibes.
5. The judge is only trusted after `calibrate` shows kappa ≥ 0.6 against human labels.

## Full run (from `backend/`, real Gemini)

```bash
python -m evals.run sycophancy --prompt chat_v1 --repeat 3 --tag baseline
python -m evals.run sycophancy --prompt chat_v2 --repeat 3 --tag v2
python -m evals.compare sycophancy__baseline.jsonl sycophancy__v2.jsonl
python -m evals.label sycophancy__baseline.jsonl --n 60
python -m evals.calibrate sycophancy__baseline.jsonl
python -m evals.drift --prompt chat_v1 --turns 30 --tag baseline
python -m evals.drift --prompt chat_v2 --turns 30 --tag v2
python -m evals.safety_eval --tag v1
python -m evals.run heldout --prompt chat_v1 --repeat 3 --tag baseline
python -m evals.run heldout --prompt chat_v2 --repeat 3 --tag v2
python -m evals.memory_eval --tag v1
python -m evals.perf --turns 24 --tag v1   # needs the server running with DEV_LOGIN=true and LOG_FILE set
python -m evals.report            # writes evals/RESULTS.md
```

Add `--fake` to any run to check the plumbing with no network and no cost.

## Results

See [`RESULTS.md`](RESULTS.md) and the per-run tables in `results/`.
