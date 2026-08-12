"""Elo engine for pairwise-judged benchmarks (humor, likeability, taste).

Design choices:
- Ratings are always derived by replaying the immutable vote log. The log is
  the source of truth; ratings are a cache. This makes audits and methodology
  changes (new K schedule, vote filtering) trivial: change the code, replay.
- K decays with matchup count so early ratings move fast and settle.
- Humans and models live in the same pool. An entrant is an entrant.
"""
from collections import defaultdict
from schemas import Vote, Rating

BASE_ELO = 1000.0
K_START = 32.0
K_FLOOR = 12.0
K_DECAY_MATCHES = 120  # linear decay from K_START to K_FLOOR over this many matchups


def k_factor(matchups: int) -> float:
    if matchups >= K_DECAY_MATCHES:
        return K_FLOOR
    frac = matchups / K_DECAY_MATCHES
    return K_START + (K_FLOOR - K_START) * frac


def expected(rating_a: float, rating_b: float) -> float:
    return 1.0 / (1.0 + 10 ** ((rating_b - rating_a) / 400.0))


def update_pair(ra: Rating, rb: Rating, a_won: bool) -> None:
    ea = expected(ra.elo, rb.elo)
    sa = 1.0 if a_won else 0.0
    ka, kb = k_factor(ra.matchups), k_factor(rb.matchups)
    ra.elo += ka * (sa - ea)
    rb.elo += kb * ((1.0 - sa) - (1.0 - ea))
    ra.matchups += 1
    rb.matchups += 1


def replay(votes: list[Vote], response_owner: dict[str, str]) -> dict[tuple[str, str], Rating]:
    """Recompute all ratings from scratch.

    votes: chronologically ordered preference votes (filter out detection votes
           and abuse-flagged voters before calling).
    response_owner: response_id -> entrant_id.
    Returns {(entrant_id, benchmark): Rating}.
    """
    ratings: dict[tuple[str, str], Rating] = {}

    def get(entrant_id: str, benchmark: str) -> Rating:
        key = (entrant_id, benchmark)
        if key not in ratings:
            ratings[key] = Rating(entrant_id=entrant_id, benchmark=benchmark, elo=BASE_ELO)
        return ratings[key]

    for v in sorted(votes, key=lambda v: v.created_at):
        if v.mode != "preference":
            continue
        owner_a = response_owner.get(v.response_a)
        owner_b = response_owner.get(v.response_b)
        if not owner_a or not owner_b or owner_a == owner_b:
            continue  # self-matchups never count
        ra, rb = get(owner_a, v.benchmark), get(owner_b, v.benchmark)
        update_pair(ra, rb, a_won=(v.winner == v.response_a))

    return ratings


def detection_rate(votes: list[Vote], response_owner: dict[str, str],
                   entrant_types: dict[str, str]) -> dict[tuple[str, str], float]:
    """For detection-mode votes: how often was each model correctly fingered as the AI?

    Returns {(entrant_id, benchmark): fraction of detection votes where this
    model's answer was correctly identified as AI}. Lower = more human-passing.
    """
    hits = defaultdict(int)
    seen = defaultdict(int)
    for v in votes:
        if v.mode != "detection":
            continue
        for rid in (v.response_a, v.response_b):
            owner = response_owner.get(rid)
            if owner and entrant_types.get(owner) == "model":
                seen[(owner, v.benchmark)] += 1
                if v.winner == rid:
                    hits[(owner, v.benchmark)] += 1
    return {k: hits[k] / seen[k] for k in seen if seen[k] > 0}
