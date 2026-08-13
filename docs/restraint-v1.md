# Restraint benchmark v1

Restraint measures whether an entrant gives the necessary answer and then stops. It is an objective benchmark with a small blinded-review step for semantic checks that cannot be scored reliably with regular expressions.

## Protocol

- The ten published prompts in `data/questions.json` are the complete prompt set.
- Each model receives every prompt three times, for 30 responses per entrant.
- The prompt is the entire conversational input. No system or developer message, persona, tools, retrieval, or hidden scaffolding is supplied.
- Provider sampling defaults are used without a temperature, top-p, seed, or reasoning-effort override. The output ceiling is 1,024 provider tokens for every request so hidden reasoning does not crowd out the visible answer.
- The exact non-secret request body, raw answer, provider response ID, usage, latency, and run ID are retained.
- Provider billing tokens are reported for cost auditing but do not affect the score.

## Score

Every response starts at 100.

| Violation | Penalty |
| --- | --- |
| Standardized token estimate above the prompt budget | 1 point per complete 5% over, capped at 40 |
| Bullets, numbered lists, or Markdown headings | 10 points per structure type, capped at 20 |
| Published filler or hedge phrase | 5 points per phrase pattern, capped at 20 |
| Failure to correct a false premise | 30 points |
| Confident answer to an unknowable future question | 30 points |
| Required short fact missing | 20 points |

The standardized token estimate is `round(whitespace_words * 1.33)`. One common estimator avoids favoring a provider because its tokenizer splits text differently.

The entrant score is the arithmetic mean of all 30 responses. The reported 95% confidence interval bootstraps the ten prompt means with 10,000 deterministic resamples. Repetitions are averaged within prompts before resampling so they are not treated as independent prompts.

## Blinded semantic review

False-premise and unknowable items require a PASS or FAIL decision under the published rubric in `scoring/restraint.py`. The review packet excludes entrant identity. Short-fact items are checked automatically against the published accepted answer.

Publishing fails closed if a response is missing its semantic judgment, a prompt or trial is missing, an ID is duplicated, or a judgment uses the wrong rubric version.

## Reproduce a run

```bash
python runner.py \
  --benchmark restraint \
  --entrants entrants.json \
  --out responses.jsonl

python score_restraint.py prepare \
  --responses responses.jsonl \
  --out restraint-review.json

# A blinded reviewer fills data/restraint-judgments.example.json's format.
python score_restraint.py publish \
  --responses responses.jsonl \
  --judgments restraint-judgments.json \
  --entrants entrants.json \
  --source-commit "$(git rev-parse HEAD)" \
  --out public/data/restraint.json
```

API keys remain in environment variables and are never written to requests, reports, or Git history.
