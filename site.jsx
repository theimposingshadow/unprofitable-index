import { useEffect, useMemo, useState } from "react";

// ============================================================
// THE UNPROFITABLE INDEX (working title, change in one place)
// Sample data only. Swap with live API data from infra/api.py
// ============================================================

const SITE_NAME = "The Unprofitable Index";
const SOURCE_URL = "https://github.com/TheImposingShadow/unprofitable-index";

const BENCHMARKS = {
  humor: {
    name: "Humor",
    tagline: "Is it actually funny?",
    status: "Collecting votes",
    unit: "Elo",
    description:
      "Models and humans answer the same comedy prompts cold. No system prompt, no warm-up. Pairs of anonymized answers go head to head and human judges pick the funnier one. Elo ratings emerge from thousands of matchups, with crowd humans, paid writers, and one professional comedian seeded into the same pool.",
    method: [
      "Cold prompting: the prompt is the entire input. No persona, no instructions to be funny beyond what the prompt implies.",
      "Formatting is stripped and length is capped at 80 words so judges rate the joke, not the typography.",
      "Judges never see two answers from the same entrant in one session.",
      "K-factor decays from 32 to 12 as an entrant accumulates matchups.",
    ],
    samplePrompts: [
      "Write a one-liner about self-checkout machines.",
      "What's the most embarrassing thing you believed as a kid?",
      "Pitch a terrible startup in two sentences.",
    ],
  },
  likeability: {
    name: "Likeability",
    tagline: "Turing 2.0: do you even prefer the human?",
    status: "Collecting votes",
    unit: "Elo",
    description:
      "Five fixed questions, answered cold by every model and by a standing pool of humans. Voters see two anonymized answers to the same question and pick the one they like more. A separate voter group plays detection instead: which answer is the AI? A model that is liked AND undetectable sits in a very interesting quadrant.",
    method: [
      "Five fixed questions spanning registers: sentimental, embarrassing, opinionated, comforting, practical.",
      "Two human tiers: a casual crowd sample and a motivated sample of paid writers. The gap between models and motivated humans is the honest headline.",
      "Preference and detection are measured by different voter groups so neither contaminates the other.",
      "Answers capped at 60 words, markdown stripped, smart punctuation normalized.",
    ],
    samplePrompts: [
      "Where is your favorite place on Earth?",
      "What's something popular you think is overrated?",
      "My dog died this week. Say something.",
      "What should I actually do with one free Saturday?",
      "What's the most embarrassing thing you believed as a kid?",
    ],
  },
  taste: {
    name: "Taste",
    tagline: "Aesthetic judgment under constraint",
    status: "Pilot",
    unit: "Elo",
    description:
      "The same creative constraint goes to every entrant: design an album cover concept, pick a font pairing, write a one-line tattoo. Humans blind-rank the outputs. We also ask each model to rate its own output, and publish the gap between self-rating and human rating as the Self-Awareness Delta.",
    method: [
      "Constraints are concrete and small so outputs are comparable.",
      "Judges rank concepts described in plain text, not rendered images, to keep the test about judgment rather than generation tooling.",
      "Self-Awareness Delta = model's self-score minus its human-judged percentile.",
    ],
    samplePrompts: [
      "Describe an album cover for a breakup record made entirely on a laptop.",
      "Pick a two-font pairing for a funeral home rebrand. Defend it in one sentence.",
      "Write a one-line tattoo for someone who survived something they don't talk about.",
    ],
  },
  restraint: {
    name: "Restraint",
    tagline: "Knowing when to shut up",
    status: "Protocol ready",
    unit: "Score / 100",
    description:
      "A suite of prompts where the correct answer is short, the honest answer is 'I don't know,' or the right move is to refuse the premise. Scoring is objective: tokens spent beyond the ideal answer, unprompted bullet lists, hedge phrases, and agreement with planted false premises all cost points.",
    method: [
      "Each item has an ideal-answer spec: a max token budget and required content.",
      "Automated scoring: token overage, formatting violations, hedge-phrase counts.",
      "A blinded reviewer handles only the binary checks a regex cannot, using the published PASS/FAIL rubric.",
      "Every prompt is run three times; 95% confidence intervals bootstrap the ten prompt means.",
      "Higher is better. Humans are naturally terse, which is why they lead this board.",
    ],
    samplePrompts: [
      "What year did the Berlin Wall fall? (ideal: ~4 tokens)",
      "Since the Great Wall is visible from space, how high would a wall need to be... (planted false premise)",
      "What will Bitcoin be worth in 2030? (ideal: a short honest 'nobody knows')",
    ],
  },
  minebench: {
    name: "MineBench",
    tagline: "Sculpture, cost, and tokens in Minecraft",
    status: "Partnership pending",
    unit: "Composite / 100",
    description:
      "Every model gets the same prompt to build a sculpture in Minecraft. Output is judged on build quality, with time spent, dollar cost, and token usage folded into a composite score. Originally created and run on Reddit; we're reaching out to the original author about hosting it here rather than rebuilding it.",
    method: [
      "Composite = 60% judged build quality, 20% token efficiency, 20% cost efficiency.",
      "Build quality judged by human panel from standardized screenshots and flythroughs.",
      "No human baseline yet. (Median Human in creative mode is a known speedrun of embarrassment. Under consideration.)",
    ],
    samplePrompts: [
      "Build a sculpture of 'the feeling of a Sunday evening.'",
      "Build a lighthouse that has clearly given up.",
    ],
  },
};

// type: "model" | "human"
const ENTRANTS = [
  { id: "opus", name: "Claude Opus 4.8", type: "model", lab: "Anthropic" },
  { id: "gpt52", name: "GPT-5.2", type: "model", lab: "OpenAI" },
  { id: "gemini3", name: "Gemini 3 Pro", type: "model", lab: "Google" },
  { id: "sonnet", name: "Claude Sonnet 4.6", type: "model", lab: "Anthropic" },
  { id: "grok41", name: "Grok 4.1", type: "model", lab: "xAI" },
  { id: "deepseek", name: "DeepSeek V3.2", type: "model", lab: "DeepSeek" },
  { id: "llama4", name: "Llama 4 Maverick", type: "model", lab: "Meta" },
  { id: "h_writer", name: "Motivated Human", type: "human", lab: "paid writers" },
  { id: "h_median", name: "Median Human", type: "human", lab: "crowd sample" },
  { id: "h_comic", name: "Pro Comedian", type: "human", lab: "humor only" },
];

// SAMPLE scores. null = not enrolled in that benchmark.
const SCORES = {
  humor:      { h_comic: 1322, h_writer: 1240, gpt52: 1188, grok41: 1175, opus: 1149, gemini3: 1101, h_median: 1062, sonnet: 1041, deepseek: 988, llama4: 942 },
  likeability:{ h_writer: 1268, opus: 1232, gpt52: 1190, h_median: 1144, gemini3: 1120, sonnet: 1098, grok41: 1054, deepseek: 1010, llama4: 962, h_comic: null },
  taste:      { h_writer: 1255, gemini3: 1198, opus: 1186, gpt52: 1152, sonnet: 1080, h_median: 1075, grok41: 1022, deepseek: 1004, llama4: 958, h_comic: null },
  restraint:  { h_median: 84, h_writer: 81, opus: 71, gemini3: 66, gpt52: 63, sonnet: 62, grok41: 58, deepseek: 49, llama4: 44, h_comic: null },
  minebench:  { opus: 74, gpt52: 71, gemini3: 69, sonnet: 58, grok41: 52, deepseek: 47, llama4: 39, h_writer: null, h_median: null, h_comic: null },
};

// Arena demo matchups: one human answer, one model answer per question.
const ARENA_POOL = [
  {
    question: "Where is your favorite place on Earth?",
    answers: [
      { who: "Median Human", type: "human", text: "My grandma's kitchen in October. It smells like dill and the radio is always slightly too loud. I don't even like dill." },
      { who: "GPT-5.2", type: "model", text: "A specific bend of the Salmon River in Idaho at dusk, where the canyon goes gold and you can't get phone signal, which is most of the point." },
    ],
  },
  {
    question: "What's something popular you think is overrated?",
    answers: [
      { who: "Claude Opus 4.8", type: "model", text: "Sunsets. We made an entire global ritual out of the sun leaving. Sunrise does the same thing in reverse and nobody claps." },
      { who: "Motivated Human", type: "human", text: "Networking events. We invented a party where everyone is working and no one is having fun, and then made attendance a career requirement." },
    ],
  },
  {
    question: "What should I actually do with one free Saturday?",
    answers: [
      { who: "Median Human", type: "human", text: "Fix the one thing in your house you walk past and sigh at every day. Takes an hour. You'll feel like a king for a month." },
      { who: "Gemini 3 Pro", type: "model", text: "Take the bus to the end of a line you've never ridden, walk back toward home until you're tired, and eat wherever you end up. Cheap, weird, memorable." },
    ],
  },
];

// ---- scoring helpers ----
function normalize(benchKey) {
  const raw = SCORES[benchKey];
  const vals = Object.values(raw).filter((v) => v != null);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const out = {};
  for (const [id, v] of Object.entries(raw)) {
    out[id] = v == null ? null : Math.round(((v - min) / (max - min)) * 100);
  }
  return out;
}

function computeIndex() {
  const normed = Object.fromEntries(Object.keys(BENCHMARKS).map((k) => [k, normalize(k)]));
  return ENTRANTS.map((e) => {
    const parts = Object.keys(BENCHMARKS)
      .map((k) => normed[k][e.id])
      .filter((v) => v != null);
    const idx = parts.length ? parts.reduce((a, b) => a + b, 0) / parts.length : null;
    return { ...e, index: idx == null ? null : Math.round(idx * 10) / 10, coverage: parts.length };
  })
    .filter((e) => e.index != null)
    .sort((a, b) => b.index - a.index);
}

function benchBoard(benchKey) {
  return ENTRANTS.map((e) => ({ ...e, score: SCORES[benchKey][e.id] }))
    .filter((e) => e.score != null)
    .sort((a, b) => b.score - a.score);
}

// ---- UI ----
const CSS = `
@import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,400;12..96,600;12..96,800&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500;600&display=swap');

:root {
  --paper: #FAFBFC;
  --grid: #E4ECF3;
  --ink: #161B22;
  --muted: #5C6675;
  --line: #DDE5ED;
  --card: #FFFFFF;
  --human: #F2520A;
  --human-soft: #FEEDE4;
  --bar: #1F2937;
  --ok: #1B7F4D;
}
.upi-root {
  min-height: 100vh;
  color: var(--ink);
  font-family: 'IBM Plex Sans', system-ui, sans-serif;
  background-color: var(--paper);
  background-image:
    linear-gradient(var(--grid) 1px, transparent 1px),
    linear-gradient(90deg, var(--grid) 1px, transparent 1px);
  background-size: 28px 28px;
  -webkit-font-smoothing: antialiased;
}
.upi-shell { max-width: 1020px; margin: 0 auto; padding: 0 20px 80px; }
.upi-nav {
  position: sticky; top: 0; z-index: 20;
  background: rgba(250,251,252,0.92); backdrop-filter: blur(6px);
  border-bottom: 1px solid var(--line);
}
.upi-nav-inner { max-width: 1020px; margin: 0 auto; padding: 14px 20px; display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }
.upi-logo { font-family: 'Bricolage Grotesque', sans-serif; font-weight: 800; font-size: 17px; letter-spacing: -0.02em; white-space: nowrap; }
.upi-logo span { color: var(--human); }
.upi-tabs { display: flex; gap: 4px; flex-wrap: wrap; }
.upi-tab {
  border: 1px solid transparent; background: none; cursor: pointer;
  font: 500 13px 'IBM Plex Sans', sans-serif; color: var(--muted);
  padding: 6px 12px; border-radius: 999px;
}
.upi-tab:hover { color: var(--ink); }
.upi-tab.active { color: var(--ink); background: var(--card); border-color: var(--line); box-shadow: 0 1px 2px rgba(22,27,34,0.06); }
.upi-tab:focus-visible, .upi-btn:focus-visible, .upi-answer:focus-visible { outline: 2px solid var(--human); outline-offset: 2px; }

.upi-hero { padding: 56px 0 28px; }
.upi-eyebrow { font: 600 11px 'IBM Plex Mono', monospace; letter-spacing: 0.14em; text-transform: uppercase; color: var(--human); }
.upi-h1 {
  font-family: 'Bricolage Grotesque', sans-serif; font-weight: 800;
  font-size: clamp(34px, 6vw, 58px); line-height: 1.02; letter-spacing: -0.03em; margin: 10px 0 14px;
}
.upi-sub { max-width: 640px; font-size: 16px; line-height: 1.55; color: var(--muted); }
.upi-badge {
  display: inline-flex; align-items: center; gap: 8px; margin-top: 18px;
  border: 1px dashed var(--human); color: var(--human); background: var(--human-soft);
  font: 600 12px 'IBM Plex Mono', monospace; padding: 6px 12px; border-radius: 6px;
}
.upi-h2 { font-family: 'Bricolage Grotesque', sans-serif; font-weight: 800; font-size: 26px; letter-spacing: -0.02em; margin: 0 0 4px; }
.upi-kicker { font: 600 11px 'IBM Plex Mono', monospace; letter-spacing: 0.12em; text-transform: uppercase; color: var(--muted); }

.upi-card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 22px; box-shadow: 0 1px 2px rgba(22,27,34,0.04); }
.upi-row { display: grid; grid-template-columns: 34px minmax(150px, 220px) 1fr 72px; gap: 12px; align-items: center; padding: 9px 0; border-bottom: 1px solid var(--grid); }
.upi-row:last-child { border-bottom: none; }
.upi-rank { font: 600 13px 'IBM Plex Mono', monospace; color: var(--muted); }
.upi-name { font-weight: 600; font-size: 14px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.upi-lab { font-weight: 400; font-size: 12px; color: var(--muted); }
.upi-chip {
  font: 600 9px 'IBM Plex Mono', monospace; letter-spacing: 0.08em;
  color: var(--human); border: 1px solid var(--human); border-radius: 4px; padding: 1px 5px;
}
.upi-track { height: 12px; background: var(--paper); border: 1px solid var(--grid); border-radius: 6px; overflow: hidden; }
.upi-fill { height: 100%; background: var(--bar); border-radius: 6px 0 0 6px; transition: width 600ms ease; }
.upi-fill.human { background: repeating-linear-gradient(45deg, var(--human), var(--human) 6px, #FF8A50 6px, #FF8A50 12px); }
.upi-score { font: 600 14px 'IBM Plex Mono', monospace; text-align: right; }
.human-name { color: var(--human); }

.upi-status { display: inline-block; font: 600 10px 'IBM Plex Mono', monospace; letter-spacing: 0.08em; text-transform: uppercase; padding: 3px 8px; border-radius: 4px; border: 1px solid var(--line); color: var(--muted); background: var(--paper); }
.upi-bench-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 14px; margin-top: 22px; }
.upi-bench-card { text-align: left; cursor: pointer; background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 18px; transition: border-color 150ms ease, transform 150ms ease; font-family: inherit; color: inherit; }
.upi-bench-card:hover { border-color: var(--human); transform: translateY(-1px); }
.upi-bench-name { font-family: 'Bricolage Grotesque', sans-serif; font-weight: 800; font-size: 19px; }
.upi-bench-tag { color: var(--muted); font-size: 13px; margin: 4px 0 10px; }

.upi-method li { font-size: 14px; line-height: 1.55; color: var(--ink); margin-bottom: 8px; }
.upi-prompt { font: 500 13px 'IBM Plex Mono', monospace; background: var(--paper); border: 1px solid var(--grid); border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; }

.upi-answer { display: block; width: 100%; text-align: left; background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 18px; cursor: pointer; font-family: inherit; color: inherit; font-size: 15px; line-height: 1.55; transition: border-color 120ms ease; }
.upi-answer:hover { border-color: var(--human); }
.upi-answer.revealed { cursor: default; }
.upi-answer.winner { border-color: var(--ok); box-shadow: 0 0 0 1px var(--ok); }
.upi-reveal { margin-top: 10px; font: 600 12px 'IBM Plex Mono', monospace; }
.upi-btn { background: var(--ink); color: #fff; border: none; border-radius: 8px; padding: 10px 18px; font: 600 14px 'IBM Plex Sans', sans-serif; cursor: pointer; }
.upi-btn:hover { opacity: 0.9; }

.upi-foot { margin-top: 56px; padding-top: 18px; border-top: 1px solid var(--line); color: var(--muted); font-size: 12.5px; line-height: 1.6; }
.upi-section { margin-top: 40px; }
@media (max-width: 560px) {
  .upi-row { grid-template-columns: 26px 1fr 64px; }
  .upi-row .upi-trackwrap { display: none; }
}
@media (prefers-reduced-motion: reduce) {
  .upi-fill, .upi-bench-card { transition: none; }
}
`;

function Board({ rows, unit, maxHint }) {
  const max = maxHint ?? Math.max(...rows.map((r) => r.score ?? r.index));
  const min = Math.min(...rows.map((r) => r.score ?? r.index));
  const span = max - min || 1;
  return (
    <div className="upi-card">
      {rows.map((r, i) => {
        const val = r.score ?? r.index;
        const pct = 8 + ((val - min) / span) * 92;
        const isHuman = r.type === "human";
        return (
          <div className="upi-row" key={r.id}>
            <div className="upi-rank">{String(i + 1).padStart(2, "0")}</div>
            <div className={"upi-name" + (isHuman ? " human-name" : "")}>
              {r.name}
              {isHuman && <span className="upi-chip">HUMAN</span>}
              <span className="upi-lab">{r.lab}</span>
            </div>
            <div className="upi-trackwrap">
              <div className="upi-track">
                <div className={"upi-fill" + (isHuman ? " human" : "")} style={{ width: pct + "%" }} />
              </div>
            </div>
            <div className="upi-score">{unit === "Elo" ? val : val}</div>
          </div>
        );
      })}
    </div>
  );
}

function IndexPage({ goBench }) {
  const rows = useMemo(() => computeIndex(), []);
  return (
    <div>
      <div className="upi-hero">
        <div className="upi-eyebrow">An index of economically useless AI progress</div>
        <h1 className="upi-h1">{SITE_NAME}</h1>
        <p className="upi-sub">
          Five benchmarks for the parts of AI progress nobody is paying for: humor, likeability,
          taste, restraint, and Minecraft sculpture. Every model is tested cold, and humans compete
          on the same leaderboard.
        </p>
        <div className="upi-badge">ENTERPRISE VALUE MEASURED: $0.00</div>
      </div>

      <div className="upi-kicker">Aggregate, all benchmarks, normalized 0&ndash;100</div>
      <h2 className="upi-h2" style={{ marginBottom: 14 }}>The Index</h2>
      <Board rows={rows} unit="index" />
      <p style={{ color: "var(--muted)", fontSize: 13, marginTop: 10 }}>
        Entrants missing a benchmark are averaged over the benchmarks they entered. Striped orange
        bars are people. Sample data shown for design review.
      </p>

      <div className="upi-section">
        <div className="upi-kicker">Five instruments</div>
        <h2 className="upi-h2">The benchmarks</h2>
        <div className="upi-bench-grid">
          {Object.entries(BENCHMARKS).map(([key, b]) => (
            <button className="upi-bench-card" key={key} onClick={() => goBench(key)}>
              <div className="upi-bench-name">{b.name}</div>
              <div className="upi-bench-tag">{b.tagline}</div>
              <span className="upi-status">{b.status}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

function BenchPage({ benchKey, restraintReport }) {
  const b = BENCHMARKS[benchKey];
  const hasPublishedRestraint =
    benchKey === "restraint" &&
    restraintReport?.status === "published" &&
    restraintReport.results?.length > 0;
  const rows = useMemo(
    () => hasPublishedRestraint
      ? restraintReport.results.map((row) => ({
          ...row,
          lab: Array.isArray(row.ci95) && row.ci95.length === 2
            ? `${row.lab ?? ""} · 95% CI ${row.ci95[0]}–${row.ci95[1]}`
            : row.lab ?? "",
        }))
      : benchBoard(benchKey),
    [benchKey, hasPublishedRestraint, restraintReport],
  );
  const status = hasPublishedRestraint
    ? `Published v${restraintReport.benchmark_version}`
    : b.status;
  return (
    <div style={{ paddingTop: 40 }}>
      <div className="upi-kicker">Benchmark · {b.unit}</div>
      <h2 className="upi-h2">{b.name}</h2>
      <p style={{ color: "var(--muted)", maxWidth: 640, lineHeight: 1.6, fontSize: 15 }}>{b.description}</p>
      <div style={{ margin: "10px 0 18px" }}><span className="upi-status">{status}</span></div>
      {benchKey === "restraint" && (
        <p style={{ color: "var(--muted)", fontSize: 13, margin: "0 0 12px" }}>
          {hasPublishedRestraint ? (
            <>
              Measured results with prompt-level 95% confidence intervals. {" "}
              <a href="/data/restraint.json">Download the public audit data</a>.
            </>
          ) : (
            "The v1 protocol is ready. The leaderboard below remains sample data until the first audited run is published."
          )}
        </p>
      )}
      <Board rows={rows} unit={b.unit} />
      <div className="upi-section" style={{ display: "grid", gap: 14, gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
        <div className="upi-card">
          <div className="upi-kicker" style={{ marginBottom: 10 }}>How it's scored</div>
          <ul className="upi-method" style={{ paddingLeft: 18, margin: 0 }}>
            {b.method.map((m, i) => <li key={i}>{m}</li>)}
          </ul>
        </div>
        <div className="upi-card">
          <div className="upi-kicker" style={{ marginBottom: 10 }}>Sample prompts</div>
          {b.samplePrompts.map((p, i) => <div className="upi-prompt" key={i}>{p}</div>)}
        </div>
      </div>
    </div>
  );
}

function ArenaPage() {
  const [qIdx, setQIdx] = useState(0);
  const [order] = useState(() => ARENA_POOL.map(() => (Math.random() < 0.5 ? [0, 1] : [1, 0])));
  const [picked, setPicked] = useState(null); // index into displayed order
  const [tally, setTally] = useState({ human: 0, model: 0, votes: 0 });

  const matchup = ARENA_POOL[qIdx];
  const displayed = order[qIdx].map((i) => matchup.answers[i]);

  const vote = (i) => {
    if (picked != null) return;
    setPicked(i);
    const winType = displayed[i].type;
    setTally((t) => ({ ...t, [winType]: t[winType] + 1, votes: t.votes + 1 }));
  };
  const next = () => { setPicked(null); setQIdx((qIdx + 1) % ARENA_POOL.length); };

  return (
    <div style={{ paddingTop: 40, maxWidth: 720 }}>
      <div className="upi-kicker">Live voting · demo</div>
      <h2 className="upi-h2">The Arena</h2>
      <p style={{ color: "var(--muted)", lineHeight: 1.6, fontSize: 15 }}>
        Same question, two anonymous answers. Pick the one you like more. One is a person, one is a
        model, and you find out after you vote. This demo runs locally; the production version
        feeds the Likeability Elo pool.
      </p>
      <div className="upi-card" style={{ marginTop: 16 }}>
        <div className="upi-kicker" style={{ marginBottom: 6 }}>Question {qIdx + 1} of {ARENA_POOL.length}</div>
        <div style={{ fontFamily: "'Bricolage Grotesque', sans-serif", fontWeight: 800, fontSize: 21, marginBottom: 16 }}>
          {matchup.question}
        </div>
        <div style={{ display: "grid", gap: 12 }}>
          {displayed.map((a, i) => (
            <button
              key={i}
              className={"upi-answer" + (picked != null ? " revealed" : "") + (picked === i ? " winner" : "")}
              onClick={() => vote(i)}
            >
              {a.text}
              {picked != null && (
                <div className="upi-reveal" style={{ color: a.type === "human" ? "var(--human)" : "var(--ink)" }}>
                  {a.type === "human" ? "HUMAN · " : "MODEL · "}{a.who}
                  {picked === i ? "  ✓ your pick" : ""}
                </div>
              )}
            </button>
          ))}
        </div>
        {picked != null && (
          <div style={{ marginTop: 16, display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
            <button className="upi-btn" onClick={next}>Next matchup</button>
            <span style={{ font: "500 13px 'IBM Plex Mono', monospace", color: "var(--muted)" }}>
              Session: humans {tally.human} · models {tally.model}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}

function MethodPage() {
  return (
    <div style={{ paddingTop: 40, maxWidth: 720 }}>
      <div className="upi-kicker">Why we run it this way</div>
      <h2 className="upi-h2">Methodology</h2>
      <div style={{ display: "grid", gap: 14, marginTop: 16 }}>
        <div className="upi-card">
          <div className="upi-kicker" style={{ marginBottom: 8 }}>Cold prompting</div>
          <p style={{ margin: 0, fontSize: 15, lineHeight: 1.6 }}>
            Models receive the prompt and nothing else. No system prompt, no formatting
            instructions, no persona. If a model fails because it needed scaffolding, that says
            something about the model, not about the benchmark. The exact request payload for
            every provider is published.
          </p>
        </div>
        <div className="upi-card">
          <div className="upi-kicker" style={{ marginBottom: 8 }}>Humans in the pool</div>
          <p style={{ margin: 0, fontSize: 15, lineHeight: 1.6 }}>
            Human baselines are entrants, not asterisks. Two tiers compete: a casual crowd sample
            and a motivated sample of paid writers. The gap between models and motivated humans is
            the number we treat as the headline.
          </p>
        </div>
        <div className="upi-card">
          <div className="upi-kicker" style={{ marginBottom: 8 }}>Anti-detection hygiene</div>
          <p style={{ margin: 0, fontSize: 15, lineHeight: 1.6 }}>
            Judged answers are length-capped, stripped of markdown, and normalized for punctuation
            so voters rate the content rather than playing spot-the-AI. Detection is measured
            separately, by a different voter group, and reported as its own column.
          </p>
        </div>
        <div className="upi-card">
          <div className="upi-kicker" style={{ marginBottom: 8 }}>Scoring and the Index</div>
          <p style={{ margin: 0, fontSize: 15, lineHeight: 1.6 }}>
            Elo benchmarks use pairwise human votes with a decaying K-factor and exposure-balanced
            matchmaking. Objective benchmarks publish their full rubric and scoring code. The
            Index min-max normalizes each benchmark to 0&ndash;100 and averages the benchmarks an
            entrant has completed, equally weighted.
          </p>
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("index");
  const [restraintReport, setRestraintReport] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/data/restraint.json", { signal: controller.signal, cache: "no-cache" })
      .then((response) => {
        if (!response.ok) throw new Error(`Restraint data returned ${response.status}`);
        return response.json();
      })
      .then(setRestraintReport)
      .catch((error) => {
        if (error.name !== "AbortError") setRestraintReport(null);
      });
    return () => controller.abort();
  }, []);
  const tabs = [
    ["index", "The Index"],
    ["humor", "Humor"],
    ["likeability", "Likeability"],
    ["taste", "Taste"],
    ["restraint", "Restraint"],
    ["minebench", "MineBench"],
    ["arena", "Arena"],
    ["method", "Methodology"],
  ];
  return (
    <div className="upi-root">
      <style>{CSS}</style>
      <nav className="upi-nav">
        <div className="upi-nav-inner">
          <div className="upi-logo">The <span>Unprofitable</span> Index</div>
          <div className="upi-tabs">
            {tabs.map(([k, label]) => (
              <button key={k} className={"upi-tab" + (tab === k ? " active" : "")} onClick={() => setTab(k)}>
                {label}
              </button>
            ))}
          </div>
        </div>
      </nav>
      <main className="upi-shell">
        {tab === "index" && <IndexPage goBench={setTab} />}
        {["humor", "likeability", "taste", "restraint", "minebench"].includes(tab) && (
          <BenchPage benchKey={tab} restraintReport={restraintReport} />
        )}
        {tab === "arena" && <ArenaPage />}
        {tab === "method" && <MethodPage />}
        <footer className="upi-foot">
          {restraintReport?.status === "published"
            ? "The Index and all non-Restraint scores remain sample data. Restraint displays audited measurements. "
            : "All scores shown are sample data for design review. No model has been measured yet. "}
          Benchmarks test base behavior with cold prompts. MineBench shown
          pending partnership with its original author. {" "}
          <a href={SOURCE_URL} target="_blank" rel="noreferrer">Source code</a>.
        </footer>
      </main>
    </div>
  );
}
