# The Unprofitable Index

An open benchmark suite for the parts of AI progress nobody is paying for: humor, likeability, taste, restraint, and Minecraft sculpture.

Models are tested cold, humans compete on the same leaderboards, and the methodology is public. The project is currently a **pre-launch prototype**. Every score shown in the website is sample data for design review. No model has been measured yet.

## What is here

- A React website with benchmark pages, sample leaderboards, methodology, and a local voting demo.
- A FastAPI and SQLite voting backend with anonymized matchups, rate-limited votes, Elo replay, and aggregate rankings.
- A cold-response collection runner for Anthropic, Gemini, OpenAI Responses, and OpenAI-compatible APIs.
- A versioned, reproducible Restraint pipeline with blind semantic review and prompt-level confidence intervals.
- The initial public prompt bank.

MineBench is represented as a planned benchmark, but its methodology and data are not included. Hosting or importing it depends on permission and collaboration with its original author.

## Methodology

1. **Cold prompting.** The prompt is the entire input. There is no system prompt, persona, or hidden scaffolding.
2. **Append-only voting.** The vote log is the source of truth. Ratings can be fully replayed after methodology or abuse-filter changes.
3. **Humans are entrants.** Crowd humans, paid writers, and specialty baselines enter the same response and Elo pools as models.
4. **Blind preference is separate from detection.** Formatting tells are normalized before preference voting. Detection votes use a separate mode and model-human matchups.
5. **The Index is transparent.** Each benchmark is min-max normalized to 0–100. Qualifying entrants are ranked by the equally weighted mean of at least three completed benchmarks.

See the implementation in [`runner.py`](runner.py), [`elo.py`](elo.py), [`aggregate.py`](aggregate.py), and [`scoring/restraint.py`](scoring/restraint.py).

## Run the website

Requires Node.js 22 or newer.

```bash
npm install
npm run dev
```

For a production build:

```bash
npm run build
```

The generated static site is written to `dist/` and is ready for a static host such as Cloudflare Pages.

## Run the API

Requires Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn api:app --reload
```

Environment variables are not loaded automatically. Export them from your secret manager or shell before starting the API. Never commit `.env` or API keys.

Important routes:

| Route | Purpose |
| --- | --- |
| `GET /matchup?benchmark=likeability&mode=preference` | Return two anonymized answers |
| `POST /vote` | Validate and append a preference or detection vote |
| `GET /leaderboard/{benchmark}` | Return one benchmark ranking |
| `GET /index` | Return the aggregate Index |
| `POST /admin/recompute` | Replay the vote log, protected by `X-Admin-Key` |

## Collect model responses

Copy [`entrants.example.json`](entrants.example.json), replace its placeholder model identifiers, and export the relevant provider keys.

```bash
export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...
export GEMINI_API_KEY=...
python runner.py \
  --benchmark restraint \
  --entrants entrants.json \
  --prompts data/questions.json \
  --out responses.jsonl
```

The runner sends the prompt as the only conversational input, applies one common output ceiling, uses provider sampling defaults without hidden tuning, and records the exact non-secret request body, token usage, cost, and latency.

Restraint v1 runs every prompt three times. Prepare its identity-blind semantic review packet and publish the verified report with:

```bash
python score_restraint.py prepare --responses responses.jsonl --out restraint-review.json
python score_restraint.py publish \
  --responses responses.jsonl \
  --judgments restraint-judgments.json \
  --entrants entrants.json \
  --source-commit "$(git rev-parse HEAD)" \
  --out public/data/restraint.json
```

See [`docs/restraint-v1.md`](docs/restraint-v1.md) for the frozen protocol and scoring rules.

## Security and privacy

- Provider keys and the admin key stay in environment variables.
- Voter fingerprints are salted hashes of minimal request metadata, not raw IP addresses.
- Votes are validated against stored prompt, benchmark, entrant, and response relationships.
- Per-fingerprint vote caps provide a first abuse-control layer. Attention checks and stronger production fraud controls remain launch blockers.
- The production database and raw response files are ignored by Git.

Review [`SECURITY.md`](SECURITY.md) before deploying or reporting a vulnerability.

## Project status

- [x] Static site prototype
- [x] Cold-response runner
- [x] Append-only vote log and Elo replay
- [x] Basic vote validation, admin authentication, and rate limiting
- [x] Restraint v1 protocol, blind-review packet, validation, and report generation
- [ ] Attention checks and production-grade voter abuse filters
- [ ] Human-answer collection
- [ ] Confidence intervals for preference-voting benchmarks
- [ ] Self-Awareness Delta for Taste
- [ ] MineBench permission and methodology partnership
- [ ] Public anonymized monthly data dumps

Contributions are welcome. Start with [`CONTRIBUTING.md`](CONTRIBUTING.md) and use an issue to discuss methodology changes before implementing them.

## License

Copyright © 2026 The Unprofitable Index contributors.

Licensed under the [GNU Affero General Public License v3.0 or later](LICENSE). Modified versions offered to users over a network must also offer those users the corresponding source code under the same license.
