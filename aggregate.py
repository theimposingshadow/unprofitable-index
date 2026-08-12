"""The Index: one number per entrant across all benchmarks.

Method (published on the site, keep this docstring in sync):
1. Within each benchmark, min-max normalize entrant scores to 0-100.
   Elo benchmarks use final Elo; objective benchmarks use their native 0-100.
2. An entrant's Index = unweighted mean of the benchmarks they entered.
3. Entrants must have entered at least MIN_COVERAGE benchmarks to appear
   on the main Index board (they still appear on individual boards).
"""

MIN_COVERAGE = 3


def minmax(scores: dict[str, float]) -> dict[str, float]:
    vals = [v for v in scores.values() if v is not None]
    if not vals:
        return {}
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    return {k: round((v - lo) / span * 100, 2) for k, v in scores.items() if v is not None}


def compute_index(benchmark_scores: dict[str, dict[str, float]],
                  min_coverage: int = MIN_COVERAGE) -> list[dict]:
    """benchmark_scores: {benchmark_key: {entrant_id: score}}.

    Returns sorted list of {entrant_id, index, coverage, per_benchmark}.
    """
    normed = {bench: minmax(scores) for bench, scores in benchmark_scores.items()}

    entrants: set[str] = set()
    for scores in normed.values():
        entrants.update(scores.keys())

    out = []
    for eid in entrants:
        parts = {bench: normed[bench][eid] for bench in normed if eid in normed[bench]}
        if len(parts) < min_coverage:
            continue
        out.append({
            "entrant_id": eid,
            "index": round(sum(parts.values()) / len(parts), 1),
            "coverage": len(parts),
            "per_benchmark": parts,
        })
    out.sort(key=lambda r: r["index"], reverse=True)
    return out
