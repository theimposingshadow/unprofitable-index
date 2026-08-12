"""Response collection harness.

Cold prompting is the whole methodology: the prompt text is the ENTIRE input.
No system prompt, no formatting instructions, no temperature games beyond a
fixed published value. If a model needs scaffolding to perform, that is a
finding, not a bug in the harness.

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
import time

import httpx

from schemas import Response, new_id, to_dict

TEMPERATURE = 1.0          # published constant; same for every model
MAX_TOKENS = 1024          # generous ceiling; word caps are enforced in judging, not generation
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


async def call_anthropic(client: httpx.AsyncClient, api_key: str, model: str, prompt: str):
    r = await client.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        json={
            "model": model,
            "max_tokens": MAX_TOKENS,
            "temperature": TEMPERATURE,
            "messages": [{"role": "user", "content": prompt}],
            # deliberately NO system prompt
        },
    )
    r.raise_for_status()
    d = r.json()
    text = "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text")
    return text, d["usage"]["input_tokens"], d["usage"]["output_tokens"]


async def call_openai_compatible(client: httpx.AsyncClient, api_key: str, model: str,
                                 prompt: str, base_url: str):
    r = await client.post(
        f"{base_url.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "max_tokens": MAX_TOKENS,
            "temperature": TEMPERATURE,
            "messages": [{"role": "user", "content": prompt}],
            # deliberately NO system message
        },
    )
    r.raise_for_status()
    d = r.json()
    usage = d.get("usage", {})
    return (d["choices"][0]["message"]["content"],
            usage.get("prompt_tokens"), usage.get("completion_tokens"))


async def collect_one(client, entrant: dict, prompt: dict, keys: dict, word_cap: int | None):
    t0 = time.time()
    if entrant["provider"] == "anthropic":
        text, in_tok, out_tok = await call_anthropic(client, keys["anthropic"], entrant["model"], prompt["text"])
    else:
        text, in_tok, out_tok = await call_openai_compatible(
            client, keys.get(entrant.get("key_name", "openai"), keys.get("openai")),
            entrant["model"], prompt["text"], entrant["base_url"])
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
    )


async def main(args):
    import os
    keys = {"anthropic": os.environ.get("ANTHROPIC_API_KEY"),
            "openai": os.environ.get("OPENAI_API_KEY")}
    entrants = [e for e in json.load(open(args.entrants))
                if e.get("type") == "model" and args.benchmark in e.get("enrolled_benchmarks", [])]
    bank = json.load(open(args.prompts))
    bench = bank["benchmarks"][args.benchmark]
    prompts = bench["prompts"]
    word_cap = bench.get("word_cap")

    sem = asyncio.Semaphore(4)
    results = []

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        async def task(e, p):
            async with sem:
                for attempt in range(3):
                    try:
                        return await collect_one(client, e, p, keys, word_cap)
                    except Exception as exc:
                        if attempt == 2:
                            print(f"FAILED {e['id']} on {p['id']}: {exc}")
                            return None
                        await asyncio.sleep(2 ** attempt * 5)

        results = await asyncio.gather(*(task(e, p) for e in entrants for p in prompts))

    with open(args.out, "a") as f:
        for r in results:
            if r:
                f.write(json.dumps(to_dict(r)) + "\n")
    ok = sum(1 for r in results if r)
    print(f"Collected {ok}/{len(results)} responses -> {args.out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--benchmark", required=True)
    ap.add_argument("--entrants", required=True)
    ap.add_argument("--prompts", default="data/questions.json")
    ap.add_argument("--out", default="responses.jsonl")
    asyncio.run(main(ap.parse_args()))
