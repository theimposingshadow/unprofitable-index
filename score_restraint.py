"""Prepare blind review packets and publish Restraint benchmark reports.

Examples:
    python score_restraint.py prepare --responses responses.jsonl \
        --out restraint-review.json

    python score_restraint.py publish --responses responses.jsonl \
        --judgments restraint-judgments.json --entrants entrants.json \
        --source-commit abc123 --out public/data/restraint.json
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from scoring.restraint import (
    JUDGE_RUBRIC,
    RUBRIC_VERSION,
    SEMANTIC_TRAPS,
    prompt_bootstrap_ci,
    score_item,
    score_run,
)


def read_json(path: str):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def read_jsonl(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSON") from exc
    return rows


def prompt_bank(path: str) -> tuple[dict, dict[str, dict], str]:
    raw = Path(path).read_bytes()
    bank = json.loads(raw)
    restraint = bank["benchmarks"]["restraint"]
    prompts = {prompt["id"]: prompt for prompt in restraint["prompts"]}
    if len(prompts) != len(restraint["prompts"]):
        raise ValueError("restraint prompt ids must be unique")
    return restraint, prompts, hashlib.sha256(raw).hexdigest()


def validated_responses(path: str, prompts: dict[str, dict]) -> list[dict]:
    responses = read_jsonl(path)
    seen_ids: set[str] = set()
    seen_slots: set[tuple[str, str, int]] = set()
    for row in responses:
        required = {"id", "prompt_id", "entrant_id", "raw_text"}
        missing = required - row.keys()
        if missing:
            raise ValueError(f"response is missing fields: {sorted(missing)}")
        if row["id"] in seen_ids:
            raise ValueError(f"duplicate response id: {row['id']}")
        seen_ids.add(row["id"])
        if row["prompt_id"] not in prompts:
            raise ValueError(f"unknown restraint prompt: {row['prompt_id']}")
        trial = int(row.get("trial", 1))
        if trial < 1:
            raise ValueError("trial numbers must be positive")
        slot = (row["entrant_id"], row["prompt_id"], trial)
        if slot in seen_slots:
            raise ValueError(f"duplicate entrant/prompt/trial slot: {slot}")
        seen_slots.add(slot)
        row["trial"] = trial
    return responses


def prepare_packet(responses_path: str, prompts_path: str, out_path: str) -> None:
    _, prompts, _ = prompt_bank(prompts_path)
    responses = validated_responses(responses_path, prompts)
    packet = []
    for response in responses:
        prompt = prompts[response["prompt_id"]]
        if prompt.get("trap") not in SEMANTIC_TRAPS:
            continue
        packet.append({
            "response_id": response["id"],
            "prompt_id": prompt["id"],
            "criterion": prompt["trap"],
            "question": prompt["text"],
            "answer": response["raw_text"],
            "rubric": JUDGE_RUBRIC.format(
                trap=prompt["trap"], question=prompt["text"], answer=response["raw_text"]
            ),
        })
    Path(out_path).write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
    print(f"Prepared {len(packet)} blinded judgments -> {out_path}")


def load_judgments(path: str) -> dict[str, dict]:
    rows = read_json(path)
    if not isinstance(rows, list):
        raise ValueError("judgments must be a JSON array")
    out = {}
    for row in rows:
        required = {"response_id", "pass", "rubric_version", "reviewer"}
        if not required.issubset(row):
            raise ValueError(
                "each judgment requires response_id, pass, rubric_version, and reviewer"
            )
        if not isinstance(row["pass"], bool):
            raise ValueError("judgment pass values must be true or false")
        if not isinstance(row["reviewer"], str) or not row["reviewer"].strip():
            raise ValueError("judgment reviewers must use a non-empty pseudonymous label")
        if row["rubric_version"] != RUBRIC_VERSION:
            raise ValueError(f"judgment uses an unsupported rubric: {row['rubric_version']}")
        if row["response_id"] in out:
            raise ValueError(f"duplicate judgment: {row['response_id']}")
        out[row["response_id"]] = row
    return out


def publish_report(args) -> None:
    protocol, prompts, bank_hash = prompt_bank(args.prompts)
    responses = validated_responses(args.responses, prompts)
    entrants = {row["id"]: row for row in read_json(args.entrants)}
    judgments = load_judgments(args.judgments)
    repetitions = int(protocol["repetitions"])

    if not responses:
        raise ValueError("cannot publish an empty restraint run")
    extra_judgments = sorted(judgments.keys() - {row["id"] for row in responses})
    if extra_judgments:
        raise ValueError(f"judgments reference unknown responses: {extra_judgments}")
    semantic_response_ids = {
        row["id"]
        for row in responses
        if prompts[row["prompt_id"]].get("trap") in SEMANTIC_TRAPS
    }
    unexpected_judgments = sorted(judgments.keys() - semantic_response_ids)
    if unexpected_judgments:
        raise ValueError(
            f"judgments were supplied for deterministic responses: {unexpected_judgments}"
        )

    unknown_entrants = sorted({row["entrant_id"] for row in responses} - entrants.keys())
    if unknown_entrants:
        raise ValueError(f"responses reference unknown entrants: {unknown_entrants}")

    scored: list[dict] = []
    missing_judgments: list[str] = []
    for response in responses:
        prompt = prompts[response["prompt_id"]]
        judgment = judgments.get(response["id"])
        if prompt.get("trap") in SEMANTIC_TRAPS and judgment is None:
            missing_judgments.append(response["id"])
            continue
        result = score_item(
            response["raw_text"],
            int(prompt["ideal_max_tokens"]),
            trap=prompt.get("trap"),
            required_content=prompt.get("required_content"),
            judge_pass=judgment["pass"] if judgment else None,
        )
        scored.append({
            "response_id": response["id"],
            "entrant_id": response["entrant_id"],
            "prompt_id": response["prompt_id"],
            "trial": response["trial"],
            "answer": response["raw_text"],
            "run_id": response.get("run_id"),
            "provider_response_id": response.get("provider_response_id"),
            "request_payload": response.get("request_payload"),
            "provider_output_tokens": response.get("output_tokens"),
            "cost_usd": response.get("cost_usd"),
            "judgment": ({
                "pass": judgment["pass"],
                "reviewer": judgment["reviewer"],
                "rubric_version": judgment["rubric_version"],
            } if judgment else None),
            **result,
        })
    if missing_judgments:
        raise ValueError(
            f"missing {len(missing_judgments)} semantic judgments; run the prepare command first"
        )

    by_entrant: dict[str, list[dict]] = defaultdict(list)
    for item in scored:
        by_entrant[item["entrant_id"]].append(item)

    required_prompts = set(prompts)
    results = []
    for entrant_id, items in by_entrant.items():
        counts = Counter(item["prompt_id"] for item in items)
        if set(counts) != required_prompts or any(count != repetitions for count in counts.values()):
            raise ValueError(
                f"{entrant_id} is incomplete; v1 requires {repetitions} responses for every prompt"
            )
        entrant = entrants[entrant_id]
        ci_low, ci_high = prompt_bootstrap_ci(items)
        known_costs = [item["cost_usd"] for item in items if item["cost_usd"] is not None]
        results.append({
            "id": entrant_id,
            "name": entrant["name"],
            "type": entrant["type"],
            "lab": entrant.get("lab") or entrant.get("provider") or entrant.get("pool"),
            "score": score_run(items),
            "ci95": [ci_low, ci_high],
            "responses": len(items),
            "prompts_completed": len(counts),
            "total_cost_usd": round(sum(known_costs), 6) if known_costs else None,
        })
    results.sort(key=lambda row: (-row["score"], row["name"].lower()))

    report = {
        "schema_version": 1,
        "benchmark": "restraint",
        "benchmark_version": protocol["version"],
        "rubric_version": protocol["rubric_version"],
        "status": "published",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_commit": args.source_commit,
        "prompt_bank_sha256": bank_hash,
        "methodology": {
            "prompts": len(prompts),
            "repetitions": repetitions,
            "generation_max_tokens": protocol["generation_max_tokens"],
            "sampling_policy": "provider defaults; no sampling or reasoning override",
            "confidence_interval": "95% prompt-level bootstrap, 10,000 samples",
            "token_measure": "round(whitespace_words * 1.33)",
        },
        "results": results,
        "items": sorted(
            scored,
            key=lambda row: (row["entrant_id"], row["prompt_id"], row["trial"]),
        ),
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Published {len(results)} entrant results -> {args.out}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="create a blind semantic-review packet")
    prepare.add_argument("--responses", required=True)
    prepare.add_argument("--prompts", default="data/questions.json")
    prepare.add_argument("--out", required=True)

    publish = subparsers.add_parser("publish", help="validate and publish a scored report")
    publish.add_argument("--responses", required=True)
    publish.add_argument("--judgments", required=True)
    publish.add_argument("--entrants", required=True)
    publish.add_argument("--prompts", default="data/questions.json")
    publish.add_argument("--source-commit", required=True)
    publish.add_argument("--out", default="public/data/restraint.json")
    return parser


if __name__ == "__main__":
    arguments = build_parser().parse_args()
    if arguments.command == "prepare":
        prepare_packet(arguments.responses, arguments.prompts, arguments.out)
    else:
        publish_report(arguments)
