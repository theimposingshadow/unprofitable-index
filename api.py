"""Voting API: serve matchups, record votes, publish leaderboards.

    pip install fastapi uvicorn
    uvicorn api:app --reload

SQLite is plenty until you have millions of votes. The vote log is append-only;
ratings are recomputed by replay (see elo.py) on a timer, not per-vote, so a
methodology change never corrupts history.
"""
import hashlib
import json
import os
import random
import secrets
import sqlite3
import time

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import elo
from aggregate import compute_index
from schemas import Vote, new_id

DB = os.environ.get("UPI_DB_PATH", "upi.sqlite")
ADMIN_KEY = os.environ.get("UPI_ADMIN_KEY", "")
FINGERPRINT_SALT = os.environ.get("UPI_FINGERPRINT_SALT", "dev-only-change-me")
VOTE_WINDOW_SECONDS = int(os.environ.get("UPI_VOTE_WINDOW_SECONDS", "60"))
MAX_VOTES_PER_WINDOW = int(os.environ.get("UPI_MAX_VOTES_PER_WINDOW", "30"))
ELO_BENCHMARKS = {"humor", "likeability", "taste"}
OBJECTIVE_BENCHMARKS = {"restraint", "minebench"}

app = FastAPI(title="The Unprofitable Index API")
allowed_origins = [
    origin.strip()
    for origin in os.environ.get("UPI_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Admin-Key"],
    )


# ---------- storage ----------
def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def init():
    conn = db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS entrants(
        id TEXT PRIMARY KEY, name TEXT, type TEXT, meta TEXT);
    CREATE TABLE IF NOT EXISTS responses(
        id TEXT PRIMARY KEY, prompt_id TEXT, entrant_id TEXT, benchmark TEXT,
        text TEXT, exposures INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS votes(
        id TEXT PRIMARY KEY, benchmark TEXT, prompt_id TEXT,
        response_a TEXT, response_b TEXT, winner TEXT,
        voter_fingerprint TEXT, mode TEXT, created_at REAL);
    CREATE TABLE IF NOT EXISTS objective_scores(
        entrant_id TEXT, benchmark TEXT, score REAL,
        PRIMARY KEY (entrant_id, benchmark));
    CREATE TABLE IF NOT EXISTS ratings_cache(
        entrant_id TEXT, benchmark TEXT, elo REAL, matchups INTEGER,
        PRIMARY KEY (entrant_id, benchmark));
    CREATE INDEX IF NOT EXISTS idx_votes_bench ON votes(benchmark, created_at);
    CREATE INDEX IF NOT EXISTS idx_resp_bench ON responses(benchmark, prompt_id);
    """)
    conn.commit()
    conn.close()


init()


def fingerprint(req: Request) -> str:
    host = req.client.host if req.client else "unknown"
    raw = f"{FINGERPRINT_SALT}|{host}|{req.headers.get('user-agent', '')}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ---------- matchup sampling ----------
@app.get("/matchup")
def get_matchup(benchmark: str, mode: str = "preference"):
    """Pick a prompt, then two answers to it from different entrants.

    Sampling favors low-exposure responses and close-rated entrants so votes
    are maximally informative. Identities are never sent to the client.
    """
    if benchmark not in ELO_BENCHMARKS:
        raise HTTPException(400, "not a pairwise benchmark")
    if mode not in {"preference", "detection"}:
        raise HTTPException(400, "mode must be preference or detection")
    conn = db()
    prompt_rows = conn.execute(
        "SELECT DISTINCT prompt_id FROM responses WHERE benchmark=?", (benchmark,)
    ).fetchall()
    if not prompt_rows:
        raise HTTPException(404, "no responses collected yet")
    prompt_id = random.choice(prompt_rows)["prompt_id"]

    rows = conn.execute(
        """SELECT r.*, e.type AS entrant_type, COALESCE(rc.elo, 1000) AS elo
           FROM responses r JOIN entrants e ON e.id=r.entrant_id
           LEFT JOIN ratings_cache rc ON rc.entrant_id=r.entrant_id AND rc.benchmark=r.benchmark
           WHERE r.benchmark=? AND r.prompt_id=? ORDER BY r.exposures ASC""",
        (benchmark, prompt_id),
    ).fetchall()
    by_entrant = {}
    for r in rows:
        by_entrant.setdefault(r["entrant_id"], r)
    pool = list(by_entrant.values())
    if len(pool) < 2:
        raise HTTPException(404, "not enough entrants on this prompt")

    if mode == "detection":
        models = [r for r in pool if r["entrant_type"] == "model"]
        humans = [r for r in pool if r["entrant_type"] == "human"]
        if not models or not humans:
            conn.close()
            raise HTTPException(404, "detection mode needs a model and a human answer")
        a = min(models, key=lambda r: r["exposures"])
        b = min(humans, key=lambda r: (r["exposures"], abs(r["elo"] - a["elo"])))
    else:
        a = pool[0]  # least exposed
        b = min(pool[1:], key=lambda r: abs(r["elo"] - a["elo"]))  # closest rating
    pair = [a, b]
    random.shuffle(pair)

    conn.executemany("UPDATE responses SET exposures = exposures + 1 WHERE id=?",
                     [(p["id"],) for p in pair])
    conn.commit()
    conn.close()
    return {
        "benchmark": benchmark,
        "mode": mode,
        "prompt_id": prompt_id,
        "answers": [{"response_id": p["id"], "text": p["text"]} for p in pair],
    }


# ---------- voting ----------
class VoteIn(BaseModel):
    benchmark: str
    prompt_id: str
    response_a: str
    response_b: str
    winner: str
    mode: str = "preference"


@app.post("/vote")
def post_vote(v: VoteIn, request: Request):
    if v.benchmark not in ELO_BENCHMARKS:
        raise HTTPException(400, "not a pairwise benchmark")
    if v.mode not in {"preference", "detection"}:
        raise HTTPException(400, "mode must be preference or detection")
    if v.response_a == v.response_b:
        raise HTTPException(400, "responses must be different")
    if v.winner not in (v.response_a, v.response_b):
        raise HTTPException(400, "winner must be one of the shown responses")
    conn = db()
    rows = conn.execute(
        """SELECT r.id, r.prompt_id, r.benchmark, r.entrant_id, e.type AS entrant_type
           FROM responses r JOIN entrants e ON e.id=r.entrant_id
           WHERE r.id IN (?, ?)""",
        (v.response_a, v.response_b),
    ).fetchall()
    if len(rows) != 2:
        conn.close()
        raise HTTPException(400, "unknown response")
    if any(r["prompt_id"] != v.prompt_id or r["benchmark"] != v.benchmark for r in rows):
        conn.close()
        raise HTTPException(400, "responses do not match the supplied prompt and benchmark")
    if rows[0]["entrant_id"] == rows[1]["entrant_id"]:
        conn.close()
        raise HTTPException(400, "responses must belong to different entrants")
    if v.mode == "detection" and {r["entrant_type"] for r in rows} != {"model", "human"}:
        conn.close()
        raise HTTPException(400, "detection votes require one model and one human response")

    voter = fingerprint(request)
    recent_votes = conn.execute(
        "SELECT COUNT(*) AS count FROM votes WHERE voter_fingerprint=? AND created_at>=?",
        (voter, time.time() - VOTE_WINDOW_SECONDS),
    ).fetchone()["count"]
    if recent_votes >= MAX_VOTES_PER_WINDOW:
        conn.close()
        raise HTTPException(429, "vote rate limit exceeded")
    conn.execute(
        "INSERT INTO votes VALUES (?,?,?,?,?,?,?,?,?)",
        (new_id(), v.benchmark, v.prompt_id, v.response_a, v.response_b,
         v.winner, voter, v.mode, time.time()),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


# ---------- ratings replay (run on a timer or after N votes) ----------
@app.post("/admin/recompute")
def recompute(x_admin_key: str | None = Header(default=None)):
    if not ADMIN_KEY:
        raise HTTPException(503, "admin endpoint is not configured")
    if not x_admin_key or not secrets.compare_digest(x_admin_key, ADMIN_KEY):
        raise HTTPException(401, "invalid admin key")
    conn = db()
    votes = [Vote(**dict(r)) for r in conn.execute(
        "SELECT id, benchmark, prompt_id, response_a, response_b, winner,"
        " voter_fingerprint, mode, created_at FROM votes ORDER BY created_at")]
    owner = {r["id"]: r["entrant_id"] for r in conn.execute("SELECT id, entrant_id FROM responses")}
    ratings = elo.replay(votes, owner)
    conn.execute("DELETE FROM ratings_cache")
    conn.executemany(
        "INSERT INTO ratings_cache VALUES (?,?,?,?)",
        [(r.entrant_id, r.benchmark, round(r.elo, 1), r.matchups) for r in ratings.values()],
    )
    conn.commit()
    conn.close()
    return {"rated": len(ratings)}


# ---------- leaderboards ----------
@app.get("/leaderboard/{benchmark}")
def leaderboard(benchmark: str):
    conn = db()
    if benchmark in ELO_BENCHMARKS:
        rows = conn.execute(
            """SELECT e.id, e.name, e.type, rc.elo AS score, rc.matchups
               FROM ratings_cache rc JOIN entrants e ON e.id=rc.entrant_id
               WHERE rc.benchmark=? ORDER BY rc.elo DESC""", (benchmark,)).fetchall()
    elif benchmark in OBJECTIVE_BENCHMARKS:
        rows = conn.execute(
            """SELECT e.id, e.name, e.type, o.score, NULL AS matchups
               FROM objective_scores o JOIN entrants e ON e.id=o.entrant_id
               WHERE o.benchmark=? ORDER BY o.score DESC""", (benchmark,)).fetchall()
    else:
        raise HTTPException(404, "unknown benchmark")
    conn.close()
    return [dict(r) for r in rows]


@app.get("/index")
def index():
    conn = db()
    scores: dict[str, dict[str, float]] = {}
    for r in conn.execute("SELECT entrant_id, benchmark, elo FROM ratings_cache"):
        scores.setdefault(r["benchmark"], {})[r["entrant_id"]] = r["elo"]
    for r in conn.execute("SELECT entrant_id, benchmark, score FROM objective_scores"):
        scores.setdefault(r["benchmark"], {})[r["entrant_id"]] = r["score"]
    names = {r["id"]: {"name": r["name"], "type": r["type"]}
             for r in conn.execute("SELECT id, name, type FROM entrants")}
    conn.close()
    board = compute_index(scores)
    for row in board:
        row.update(names.get(row["entrant_id"], {}))
    return board
