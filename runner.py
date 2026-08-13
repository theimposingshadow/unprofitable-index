"""Response collection harness.

Cold prompting is the whole methodology: the prompt text is the ENTIRE input.
No system prompt, no formatting instructions, and no sampling overrides. If a
model needs scaffolding to perform, that is a finding, not a bug in the harness.

Usage:
    export ANTHROPIC_API_KEY=... OPENAI_API_KEY=...
    python runner.py --benchmark likeability --entrants entrants.json \
        --prompts data/questions.json --out responses.jsonl

Requires: pip install httpx
"""
import argparse
import asyncio
import json
import re
import os
import time

import httpx

from schemas import Response, new_id, to_dict

MAX_TOKENS = 1024          # default; benchmarks may publish their own common ceiling
TIMEOUT = httpx.Timeout(120.0)

# $/1M tokens (input, output). Update from provider pricing pages before runs.
PRICING = {
    # "model-string": (input_per_m, output_per_m),
}


def normalize_answer(text: str, word_cap: int | None) -> str:
    """Strip the tells so judges rate content, not typography.

    - remove markdown emphasis, headers, code fences, list markers
    - normalize smart punctuation
    - collapse whitespace
    - hard cap at word_cap words (cap is published per benchmark)
    """
    t = text.strip()
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"^#{1,6}\s+", "", t, flags=re.M)
    t = re.sub(r"[*_]{1,3}([^*_]+)[*_]{1,3}", r"\1", t)
    t = re.sub(r"^\s*[-*+]\s+", "", t, flags=re.M)
    t = re.sub(r"^\s*\d+[.)]\s+", "", t, flags=re.M)
    t = t.replace("\u2014", ", ").replace("\u2013", "-")   # em/en dashes are a known tell
    t = t.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'").replace("\u2018", "'")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    if word_cap:
        words = t.split(" ")
        if len(words) > word_cap:
            t = " ".join(words[:word_cap]).rstrip(",;: ") + "."
    return t


def cost_usd(model: str, in_tok: int, out_tok: int) -> float | None:
    if model not in PRICING:
        return None
    pi, po = PRICING[model]
    return round((in_tok * pi + out_tok * po) / 1_000_000, 6)


async def call_anthropic(client: httpx.AsyncClient, api_key: str, model: str,
                         prompt: str, max_tokens: int):
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
        # deliberately NO system prompt
    }
    r = await client.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        json=payload,
    )
    r.raise_for_status()
    d = r.json()
    text = "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text")
    return (text, d["usage"]["input_tokens"], d["usage"]["output_tokens"],
            d.get("id"), payload)


async def call_openai_compatible(client: httpx.AsyncClient, api_key: str, model: str,
                                 prompt: str, base_url: str, max_tokens: int):
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
        # deliberately NO system message
    }
    r = await client.post(
        f"{base_url.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload,
    )
    r.raise_for_status()
    d = r.json()
    usage = d.get("usage", {})
    return (d["choices"][0]["message"]["content"],
            usage.get("prompt_tokens"), usage.get("completion_tokens"),
            d.get("id"), payload)


async def call_gemini(client: httpx.AsyncClient, api_key: str, model: str,
                      prompt: str, max_tokens: int):
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "candidateCount": 1,
            "maxOutputTokens": max_tokens,
        },
        # deliberately NO systemInstruction
    }
    r = await client.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": api_key},
        json=payload,
    )
    r.raise_for_status()
    d = r.json()
    candidates = d.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned no candidates")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(part.get("text", "") for part in parts)
    usage = d.get("usageMetadata", {})
    return (text, usage.get("promptTokenCount"), usage.get("candidatesTokenCount"),
            d.get("responseId"), payload)


async def call_openai_responses(client: httpx.AsyncClient, api_key: str, model: str,
                                prompt: str, max_tokens: int):
    payload = {
        "model": model,
        "input": [{
            "role": "user",
            "content": [{"type": "input_text", "text": prompt}],
        }],
        "max_output_tokens": max_tokens,
        "store": False,
        # deliberately NO instructions/developer/system content and no tools
    }
    r = await client.post(
        "https://api.openai.com/v1/responses",
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload,
    )
    r.raise_for_status()
    d = r.json()
    text_parts = []
    for item in d.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "output_text":
                text_parts.append(content.get("text", ""))
    text = "".join(text_parts)
    if not text:
        raise ValueError("OpenAI Responses API returned no output text")
    usage = d.get("usage", {})
    return (text, usage.get("input_tokens"), usage.get("output_tokens"), d.get("id"), payload)


def api_key_for(entrant: dict) -> str:
    default_env = {
        "anthropic": "ANTHROPIC_API_KEY",
        "openai_responses": "OPENAI_API_KEY",
        "openai_compatible": "OPENAI_API_KEY",
        "gemini": "GEMINI_API_KEY",
    }
    key_env = entrant.get("key_env") or default_env.get(entrant["provider"])
    if not key_env:
        raise ValueError(f"No API-key environment variable configured for {entrant['id']}")
    key = os.environ.get(key_env)
    if not key:
        raise ValueError(f"Missing required environment variable {key_env}")
    return key


async def collect_one(client, entrant: dict, prompt: dict, word_cap: int | None,
                      max_tokens: int, run_id: str, trial: int):
    t0 = time.time()
    api_key = api_key_for(entrant)
    if entrant["provider"] == "anthropic":
        result = await call_anthropic(client, api_key, entrant["model"], prompt["text"], max_tokens)
    elif entrant["provider"] == "openai_responses":
        result = await call_openai_responses(
            client, api_key, entrant["model"], prompt["text"], max_tokens
        )
    elif entrant["provider"] == "openai_compatible":
        result = await call_openai_compatible(
            client, api_key, entrant["model"], prompt["text"], entrant["base_url"], max_tokens)
    elif entrant["provider"] == "gemini":
        result = await call_gemini(client, api_key, entrant["model"], prompt["text"], max_tokens)
    else:
        raise ValueError(f"Unsupported provider: {entrant['provider']}")
    text, in_tok, out_tok, provider_response_id, payload = result
    return Response(
        id=new_id(),
        prompt_id=prompt["id"],
        entrant_id=entrant["id"],
        text=normalize_answer(text, word_cap),
        raw_text=text,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cost_usd=cost_usd(entrant["model"], in_tok or 0, out_tok or 0),
        latency_s=round(time.time() - t0, 3),
        run_id=run_id,
        trial=trial,
        provider_response_id=provider_response_id,
        request_payload=payload,
    )


async def main(args):
    entrants = [e for e in json.load(open(args.entrants))
                if e.get("type") == "model" and args.benchmark in e.get("enrolled_benchmarks", [])]
    bank = json.load(open(args.prompts))
    bench = bank["benchmarks"][args.benchmark]
    prompts = bench["prompts"]
    word_cap = bench.get("word_cap")
    repetitions = args.repetitions or int(bench.get("repetitions", 1))
    max_tokens = int(bench.get("generation_max_tokens", MAX_TOKENS))
    run_id = args.run_id or new_id()

    sem = asyncio.Semaphore(4)
    results = []

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        async def task(e, p, trial):
            async with sem:
                for attempt in range(3):
                    try:
                        return await collect_one(
                            client, e, p, word_cap, max_tokens, run_id, trial
                        )
                    except Exception as exc:
                        if attempt == 2:
                            print(f"FAILED {e['id']} on {p['id']}: {exc}")
                            return None
                        await asyncio.sleep(2 ** attempt * 5)

        results = await asyncio.gather(*(
            task(e, p, trial)
            for e in entrants
            for p in prompts
            for trial in range(1, repetitions + 1)
        ))

    with open(args.out, "a") as f:
        for r in results:
            if r:
                f.write(json.dumps(to_dict(r)) + "\n")
    ok = sum(1 for r in results if r)
    print(f"Run {run_id}: collected {ok}/{len(results)} responses -> {args.out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--benchmark", required=True)
    ap.add_argument("--entrants", required=True)
    ap.add_argument("--prompts", default="data/questions.json")
    ap.add_argument("--out", default="responses.jsonl")
    ap.add_argument("--repetitions", type=int, help="override the benchmark protocol")
    ap.add_argument("--run-id", help="stable identifier for this collection run")
    asyncio.run(main(ap.parse_args()))
