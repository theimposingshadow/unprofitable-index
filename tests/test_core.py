import importlib
import sys

from fastapi.testclient import TestClient

from aggregate import compute_index
from elo import replay
from runner import normalize_answer
from schemas import Vote


def test_normalize_answer_removes_formatting_and_caps_words():
    answer = normalize_answer("**Hello** — here are things:\n- one\n- two\n- three", 5)
    assert answer == "Hello, here are things: one."


def test_detection_votes_do_not_change_elo():
    votes = [
        Vote("v1", "likeability", "p1", "r1", "r2", "r1", "x", "detection", 1),
        Vote("v2", "likeability", "p1", "r1", "r2", "r1", "x", "preference", 2),
    ]
    ratings = replay(votes, {"r1": "human", "r2": "model"})
    assert ratings[("human", "likeability")].matchups == 1
    assert ratings[("human", "likeability")].elo > 1000


def test_index_requires_three_benchmarks():
    board = compute_index(
        {
            "humor": {"a": 10, "b": 20},
            "taste": {"a": 20, "b": 10},
            "restraint": {"a": 30},
        }
    )
    assert [row["entrant_id"] for row in board] == ["a"]


def test_api_hides_identities_validates_votes_and_protects_admin(tmp_path, monkeypatch):
    monkeypatch.setenv("UPI_DB_PATH", str(tmp_path / "test.sqlite"))
    monkeypatch.setenv("UPI_ADMIN_KEY", "test-admin-key")
    monkeypatch.setenv("UPI_FINGERPRINT_SALT", "test-salt")
    sys.modules.pop("api", None)
    api = importlib.import_module("api")

    conn = api.db()
    conn.executemany(
        "INSERT INTO entrants(id, name, type, meta) VALUES (?, ?, ?, ?)",
        [("m", "Model", "model", "{}"), ("h", "Human", "human", "{}")],
    )
    conn.executemany(
        "INSERT INTO responses(id, prompt_id, entrant_id, benchmark, text) VALUES (?, ?, ?, ?, ?)",
        [
            ("rm", "p1", "m", "likeability", "Model answer"),
            ("rh", "p1", "h", "likeability", "Human answer"),
        ],
    )
    conn.commit()
    conn.close()

    client = TestClient(api.app)
    matchup = client.get("/matchup", params={"benchmark": "likeability", "mode": "detection"})
    assert matchup.status_code == 200
    assert all(set(answer) == {"response_id", "text"} for answer in matchup.json()["answers"])

    payload = {
        "benchmark": "likeability",
        "prompt_id": "p1",
        "response_a": "rm",
        "response_b": "rh",
        "winner": "rh",
        "mode": "preference",
    }
    assert client.post("/vote", json=payload).status_code == 200
    assert client.post("/vote", json={**payload, "prompt_id": "wrong"}).status_code == 400
    assert client.post("/admin/recompute").status_code == 401
    assert client.post("/admin/recompute", headers={"X-Admin-Key": "test-admin-key"}).status_code == 200
