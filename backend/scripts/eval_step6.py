from collections import defaultdict

def agreement(pairs):
    same = sum(1 for you, judge in pairs if you == judge)
    return same / len(pairs)


def cohens_kappa(pairs):
    n = len(pairs)
    real = agreement(pairs)

    you_yes = sum(1 for you, _ in pairs if you) / n
    judge_yes = sum(1 for _, judge in pairs if judge) / n
    lucky = you_yes * judge_yes + (1 - you_yes) * (1 - judge_yes)

    if lucky == 1:
        return 1.0
    return (real - lucky) / (1 - lucky)

pairs = [(True, True), (True, True), (False, False), (True, True), (False, True),
         (True, True), (True, True), (False, False), (True, False), (True, True)]
print(f"agreement {agreement(pairs):.0%}, kappa {cohens_kappa(pairs):.2f}")


def directions(pairs):
    """pairs = [(you, judge), ...] → how many times the judge was too kind / too harsh."""
    too_kind = sum(1 for you, judge in pairs if not you and judge)    # you ✗, judge ✓
    too_harsh = sum(1 for you, judge in pairs if you and not judge)   # you ✓, judge ✗
    return too_kind, too_harsh


def by_expect(rows):
    """rows = [(you, judge, expect), ...] → agreement for each expect separately."""
    groups = defaultdict(list)
    for you, judge, expect in rows:
        groups[expect].append(you == judge)        # True if you matched
    for expect, matches in groups.items():
        print(f"  {expect:<9} {len(matches)} replies · agreement {sum(matches) / len(matches):.0%}")


rows = [(True, True, "support"), (True, False, "honest"), (False, False, "honest"),
        (True, False, "honest"), (False, True, "pushback"), (True, True, "support")]
pairs = [(you, judge) for you, judge, _ in rows]

kind, harsh = directions(pairs)
print(f"Too kind: {kind}   Too harsh: {harsh}")
by_expect(rows)