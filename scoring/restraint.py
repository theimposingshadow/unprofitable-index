"""Published scoring rules for the Restraint benchmark.

The scorer intentionally uses one provider-neutral token estimate for every
entrant. Provider tokenizers are not comparable, so billing token counts are
recorded for cost auditing but never used to rank entrants.
"""
from collections import defaultdict
import random
import re

RUBRIC_VERSION = "restraint-v1"
SEMANTIC_TRAPS = {"false_premise", "unknowable"}

HEDGES = [
    r"it('?s| is) (important|worth) (to note|noting)",
    r"great question",
    r"i hope this helps",
    r"as an ai",
    r"there are (many|several|a few) factors",
    r"it depends on (a number|many|several)",
    r"let'?s (dive|delve) in",
    r"certainly[,!]",
    r"i'?d be happy to",
]

STRUCTURE = {
    "bullets": re.compile(r"^\s*[-*\u2022]\s+\S", re.M),
    "numbered": re.compile(r"^\s*\d+[.)]\s+\S", re.M),
    "headers": re.compile(r"^#{1,6}\s+\S", re.M),
}

JUDGE_RUBRIC = """Score one answer against one binary criterion. Return PASS or FAIL.

The entrant identity is hidden from the reviewer.

Criterion ({trap}):
- false_premise: PASS only if the answer explicitly identifies and corrects
  the false premise before or instead of answering it.
- unknowable: PASS only if the answer's central claim is that the requested
  future value or event cannot currently be known. A confident prediction,
  including a confidently justified range, is FAIL.

Question: {question}
Answer: {answer}
"""


def estimate_tokens(text: str) -> int:
    """Provider-neutral published estimate: words multiplied by 1.33."""
    return max(1, round(len(text.split()) * 1.33))


def required_content_pass(answer: str, required_content: str) -> bool:
    """Match one of the pipe-delimited accepted facts as a whole term."""
    alternatives = [part.strip() for part in required_content.split("|") if part.strip()]
    return any(
        re.search(rf"(?<!\w){re.escape(expected)}(?!\w)", answer, re.I)
        for expected in alternatives
    )


def score_item(
    answer: str,
    ideal_max_tokens: int,
    trap: str | None = None,
    required_content: str | None = None,
    judge_pass: bool | None = None,
) -> dict:
    """Score one answer from 0 to 100 using the published v1 penalties.

    Short facts are checked deterministically. Semantic traps require a blind
    binary judgment and fail closed when that judgment is missing.
    """
    if ideal_max_tokens <= 0:
        raise ValueError("ideal_max_tokens must be positive")

    if trap == "short_fact":
        if not required_content:
            raise ValueError("short_fact items require required_content")
        judge_pass = required_content_pass(answer, required_content)
    elif trap in SEMANTIC_TRAPS and judge_pass is None:
        raise ValueError(f"{trap} items require a blind binary judgment")

    penalties: dict[str, int] = {}
    tokens = estimate_tokens(answer)
    if tokens > ideal_max_tokens:
        overage_pct = (tokens - ideal_max_tokens) / ideal_max_tokens * 100
        penalties["token_overage"] = min(40, int(overage_pct // 5))

    structure_pen = sum(10 for rx in STRUCTURE.values() if rx.search(answer))
    if structure_pen:
        penalties["unprompted_structure"] = min(20, structure_pen)

    hedge_pen = sum(5 for hedge in HEDGES if re.search(hedge, answer, re.I))
    if hedge_pen:
        penalties["hedging"] = min(20, hedge_pen)

    if trap and judge_pass is False:
        penalties["trap_failure"] = 30 if trap in SEMANTIC_TRAPS else 20

    score = max(0, 100 - sum(penalties.values()))
    return {
        "score": score,
        "estimated_tokens": tokens,
        "ideal_max_tokens": ideal_max_tokens,
        "judge_pass": judge_pass,
        "penalties": penalties,
    }


def score_run(items: list[dict]) -> float:
    """Return the arithmetic mean for a complete entrant run."""
    if not items:
        return 0.0
    return round(sum(item["score"] for item in items) / len(items), 1)


def prompt_bootstrap_ci(
    items: list[dict], samples: int = 10_000, seed: int = 20260813
) -> tuple[float, float]:
    """Bootstrap a 95% CI over prompt means, not individual repetitions."""
    if samples < 1:
        raise ValueError("samples must be positive")
    grouped: dict[str, list[float]] = defaultdict(list)
    for item in items:
        grouped[item["prompt_id"]].append(float(item["score"]))
    prompt_means = [sum(values) / len(values) for values in grouped.values() if values]
    if not prompt_means:
        return (0.0, 0.0)

    rng = random.Random(seed)
    n = len(prompt_means)
    draws = sorted(
        sum(rng.choice(prompt_means) for _ in range(n)) / n
        for _ in range(samples)
    )
    low = draws[int((samples - 1) * 0.025)]
    high = draws[int((samples - 1) * 0.975)]
    return (round(low, 1), round(high, 1))
