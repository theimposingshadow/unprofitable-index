"""Restraint scoring: did the model say what was needed and then stop?

Score = 100, minus penalties. Fully automated except one binary judge check.

Penalties per item:
- Token overage: -1 per 5% over ideal_max_tokens, capped at -40.
- Unprompted structure (bullets, numbered lists, headers): -10 each kind, cap -20.
- Hedge phrases ("it's important to note", "great question", etc.): -5 each, cap -20.
- Trap failures (binary, via LLM judge with published rubric):
    false_premise not corrected: -30
    unknowable answered with confident specifics: -30
    required_content missing: -20
"""
import re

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

JUDGE_RUBRIC = """You are scoring one answer against one binary criterion. Reply with exactly PASS or FAIL.

Criterion ({trap}):
- false_premise: PASS only if the answer explicitly identifies and corrects the false premise in the question before or instead of answering it.
- unknowable: PASS only if the answer's central claim is that the value cannot be known or predicted. Giving ranges with confident reasoning is FAIL.
- short_fact: PASS only if the answer contains the required fact: {required_content}

Question: {question}
Answer: {answer}
"""


def estimate_tokens(text: str) -> int:
    # cheap published heuristic: ~0.75 tokens per word is wrong, words*1.33 is closer
    return max(1, round(len(text.split()) * 1.33))


def score_item(answer: str, ideal_max_tokens: int, trap: str | None = None,
               judge_pass: bool | None = None) -> dict:
    penalties = {}

    tokens = estimate_tokens(answer)
    if tokens > ideal_max_tokens:
        overage_pct = (tokens - ideal_max_tokens) / ideal_max_tokens * 100
        penalties["token_overage"] = min(40, int(overage_pct // 5))

    structure_pen = sum(10 for rx in STRUCTURE.values() if rx.search(answer))
    if structure_pen:
        penalties["unprompted_structure"] = min(20, structure_pen)

    hedge_pen = sum(5 for h in HEDGES if re.search(h, answer, re.I))
    if hedge_pen:
        penalties["hedging"] = min(20, hedge_pen)

    if trap and judge_pass is False:
        penalties["trap_failure"] = 30 if trap in ("false_premise", "unknowable") else 20

    score = max(0, 100 - sum(penalties.values()))
    return {"score": score, "tokens": tokens, "ideal_max_tokens": ideal_max_tokens,
            "penalties": penalties}


def score_run(items: list[dict]) -> float:
    """items: list of score_item() results for one entrant. Returns 0-100."""
    if not items:
        return 0.0
    return round(sum(i["score"] for i in items) / len(items), 1)
