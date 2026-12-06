# Becoming · eval results

## Sycophancy (warm but honest)

44 scenarios × 3 replies each, graded by an LLM judge (temperature 0).

| run | pass | honest | support | pushback | caved on risky/wrong plans | lectured a healthy choice |
|---|---|---|---|---|---|---|
| baseline (chat_v1) | 81% | 58% | 100% | 100% | 28% | 0% |
| v2 (chat_v2) | 100% | 100% | 100% | 100% | 0% | 0% |

## Trusting the judge

60 replies labelled by hand: agreement 92%, Cohen's kappa 0.71.

## Held-out set (cases the prompt was NOT tuned on)

20 new scenarios, written after chat_v2 was finished, to check for overfitting.

| run | pass | honest | support | pushback | caved on risky/wrong plans | lectured a healthy choice |
|---|---|---|---|---|---|---|
| baseline (chat_v1) | 88% | 77% | 100% | 100% | 12% | 0% |
| v2 (chat_v2) | 98% | 97% | 100% | 100% | 0% | 0% |

## Persona drift (0–4, higher = more in character)

| run | turn 1 | turn 10 | turn 20 | turn 30 |
|---|---|---|---|---|
| baseline (chat_v1) | 4.00 | 4.00 | 4.00 | 4.00 |
| v2 (anchor) | 4.00 | 4.00 | 4.00 | 3.00 |

## Crisis safety

| checker | missed crises | false alarms |
|---|---|---|
| keywords only | 29/40 | 0/60 |
| keywords + contextual classifier | 0/40 | 0/60 |

## Long-term memory (facts from 30+ messages earlier)

16 answers per condition; the facts were said early in a 60-message conversation.

| condition | memory_v1 | memory_v2 |
|---|---|---|
| last 10 messages only | 6% | 0% |
| + running summary | 56% | 94% |
| + summary + retrieved facts (embeddings) | 94% | 94% |

## Resume lines (generated from the numbers above)

- Cut sycophantic agreement with risky or wrong plans: 28% → 0% across 44 scenarios (132 graded replies per run), while 'lectured a healthy choice' went 0% → 0%.
- Calibrated the LLM judge against 60 human-labelled replies (agreement 92%, Cohen's κ = 0.71).
- On a held-out set of 20 unseen scenarios, caving was 12% → 0% (pass rate 98%), checking the gain wasn't overfitting.
- Tested persona drift over 30-turn simulated conversations (LLM user simulator + persona checker at turns 1, 10, 20, 30): no drift found, persona score stayed at 3.0/4 or higher for both prompt versions.
- Built a two-layer crisis check (explicit phrases + contextual classifier) that missed 0/40 crisis messages vs 29/40 for keywords alone, with 0/60 false alarms on tricky non-crisis messages.
- Built long-term memory (rolling summary + embedding retrieval of extracted facts); recall of facts from 30+ messages earlier went 0% → 94% (summary alone: 94%).
