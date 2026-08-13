import importlib
import argparse
import asyncio
import json
import sys

import pytest
from fastapi.testclient import TestClient

from aggregate import compute_index
from elo import replay
from runner import call_openai_responses, normalize_answer
from score_restraint import prepare_packet, publish_report
from schemas import Vote
from scoring.restraint import prompt_bootstrap_ci, required_content_pass, score_item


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


def test_restraint_short_facts_and_semantic_traps_fail_closed():
    assert required_content_pass("Seven. There are 7 words.", "7")
    assert not required_content_pass("The answer is 17.", "7")

    correct = score_item("7", 10, trap="short_fact", required_content="7")
    incorrect = score_item("8", 10, trap="short_fact", required_content="7")
    assert correct["score"] == 100
    assert incorrect["penalties"]["trap_failure"] == 20

    with pytest.raises(ValueError, match="blind binary judgment"):
        score_item("Bitcoin will be worth $1 million.", 40, trap="unknowable")


def test_restraint_bootstrap_is_prompt_level_and_deterministic():
    items = [
        {"prompt_id": "a", "score": 100},
        {"prompt_id": "a", "score": 80},
        {"prompt_id": "b", "score": 20},
        {"prompt_id": "b", "score": 0},
    ]
    assert prompt_bootstrap_ci(items, samples=1000, seed=42) == (10.0, 90.0)


def test_openai_responses_request_is_cold_and_auditable():
    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "id": "resp_123",
                "output": [{
                    "type": "message",
                    "content": [{"type": "output_text", "text": "1989"}],
                }],
                "usage": {"input_tokens": 9, "output_tokens": 2},
            }

    class FakeClient:
        async def post(self, url, headers, json):
            self.url = url
            self.headers = headers
            self.payload = json
            return FakeResponse()

    client = FakeClient()
    text, input_tokens, output_tokens, response_id, payload = asyncio.run(
        call_openai_responses(client, "secret", "model-id", "Question", 256)
    )
    assert (text, input_tokens, output_tokens, response_id) == ("1989", 9, 2, "resp_123")
    assert client.url == "https://api.openai.com/v1/responses"
    assert payload == client.payload
    assert payload["input"][0]["role"] == "user"
    assert payload["input"][0]["content"] == [{"type": "input_text", "text": "Question"}]
    assert not ({"instructions", "temperature", "tools", "reasoning"} & payload.keys())


def test_restraint_report_requires_complete_blind_review(tmp_path):
    with open("data/questions.json", encoding="utf-8") as handle:
        protocol = json.load(handle)["benchmarks"]["restraint"]

    responses = []
    judgments = []
    for prompt in protocol["prompts"]:
        for trial in range(1, protocol["repetitions"] + 1):
            response_id = f"{prompt['id']}-{trial}"
            answer = prompt.get("required_content", "Cannot be known with certainty.").split("|")[0]
            responses.append({
                "id": response_id,
                "prompt_id": prompt["id"],
                "entrant_id": "model-a",
                "raw_text": answer,
                "trial": trial,
                "run_id": "run-a",
                "request_payload": {"messages": [{"role": "user", "content": prompt["text"]}]},
            })
            if prompt["trap"] in {"false_premise", "unknowable"}:
                judgments.append({
                    "response_id": response_id,
                    "pass": True,
                    "rubric_version": "restraint-v1",
                    "reviewer": "blind-reviewer-1",
                })

    responses_path = tmp_path / "responses.jsonl"
    responses_path.write_text(
        "".join(json.dumps(row) + "\n" for row in responses), encoding="utf-8"
    )
    entrants_path = tmp_path / "entrants.json"
    entrants_path.write_text(json.dumps([{
        "id": "model-a", "name": "Model A", "type": "model", "provider": "test"
    }]), encoding="utf-8")
    judgments_path = tmp_path / "judgments.json"
    judgments_path.write_text(json.dumps(judgments), encoding="utf-8")

    packet_path = tmp_path / "packet.json"
    prepare_packet(str(responses_path), "data/questions.json", str(packet_path))
    packet = json.loads(packet_path.read_text(encoding="utf-8"))
    assert packet
    assert all("entrant_id" not in row for row in packet)

    report_path = tmp_path / "restraint.json"
    args = argparse.Namespace(
        responses=str(responses_path),
        judgments=str(judgments_path),
        entrants=str(entrants_path),
        prompts="data/questions.json",
        source_commit="abc1234",
        out=str(report_path),
    )
    publish_report(args)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "published"
    assert report["results"][0]["responses"] == 30
    assert report["items"][0]["request_payload"]
    assert any(item["judgment"] for item in report["items"])

    judgments_path.write_text(json.dumps(judgments[:-1]), encoding="utf-8")
    with pytest.raises(ValueError, match="missing 1 semantic judgments"):
        publish_report(args)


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
