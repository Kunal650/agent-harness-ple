# Dost Engineering Harness: deliverable-first discipline, and what actually broke

**Headline finding.** At zero budget, our binding constraint was never the
protocol — it was everything below it. Almost every real dev attempt scored 0.0
(first non-zero: roof-deck-design 0.0143), yet each failure moved
one layer down the stack: model serving died, then the
model would not write deliverables, then files were invalid, then templates
were ignored, then content was thin, and finally — with every deterministic
gate passing — the engineering values themselves were wrong. This writeup
reports the zeros honestly and shows the harness defences each layer forced
us to build. Declared model: `google-cloud/gemini-4-neon`.

![Figure 1 — architecture](figures/fig1-architecture.png)

## Insight & Failure Analysis

Dev setup (documented per rules): no paid API, no local GPU. Attempts ran
the official kit in free GitHub Actions against, in turn, self-hosted
Gemma 4 26B and Qwen3-14B on a free Kaggle GPU tunnel, then a personal free
Gemini API key (`gemini-3.5-flash-lite`, three times `gemini-3.8-flash`). Logs were
sanitised to scores, counts and file sizes; no gated content was retained.
Mock pipeline and official kit check (mock endpoint: build/model/listen/
smoke/MCP) pass. Real attempts, mostly one checks-graded wind task:

| Layer reached | Evidence | Fix it forced |
|---|---|---|
| Serving | Gemma tunnel died after ~10–13 calls on every restart (HTTP 502); Qwen health 200, first real call 502; stronger flash failed serving-side 3/3 (503, 429 quota, 503 on fresh quota) | context caps derived from served window (720k→45k chars), health probe, sanitised diagnostics |
| Discipline | flash-lite: 55–71 calls, 0–5 writes, no zip; later emit=0, 12 direct writes, thin files | forced emit by tool-call 4; direct deliverable writes hard-blocked |
| Packaging | zip with all 5 files scored 0 twice: wrong directory, then invalid placeholder content | stage every candidate dir; deterministic generators; exact-name whitelist (a sweep once made a 2.69 MB zip) |
| Template | generic files ignored shipped xlsx/dxf structure; DXF fill failed to a 193B stub, and the first non-zero task (roof-deck 0.0143) still failed completeness on a tiny193 generic DXF | template discovery + structure-only scan; fill sheets/headers/layers, preserve rest byte-for-byte; generic DXF is now always a rich sheet (frame/grid/dims/title/notes, several KB) |
| Depth | emit happened but verified=0, 586B PDF, 271B memo | depth gate: thin emit rejected with exact missing fields |
| Values | verified=5, richness rich, completeness PASS, zip ~25 KB — score still 0; traceable 5/5 yet conflicts=1 | expression recompute, unit/dimension checks, source traceability, conflict gate (below) |

Three lessons generalise. First, a health check proves a tunnel is up, not
that serving survives a real payload. Second, verification machinery is
useless if content never routes through it — hence hard-blocking every
creation path except the structured emit tool. Third, gates must count
depth, not items: five key results without expressions verify nothing.

![Figure 3 — failure breakdown](figures/fig3-failure-breakdown.png)

## Engineering Reasoning

Three roles in fresh contexts: a read-only **planner** inventories inputs
and templates (structure only: sheet names, capped headers/labels, DXF
layers) and extracts a deliverables table with exact paths, units and
source locators; a **worker** computes and emits; a read-only **verifier**
that never sees worker reasoning walks a deterministic checklist
(deliverables, templates, instruction must/limit clauses, re-derived
numbers, units, cross-file consistency) and passes only if every item
passes. At most two fix rounds follow; `done` is guaranteed by wrap-up and
cancel handlers, with a final message listing files, method, key results
and assumptions.

The core choice is **deliverable-first via structured spec**. Deliverables
are the vast majority of every score, and weak models hand-writing xlsx/
pdf/dxf as text produce invalid placeholders. So the model emits one JSON
spec — key results, sections, calculations, tables, drawing, assumptions —
and code generates valid files (stdlib xlsx with numeric cells, PDF, DXF,
markdown), filling shipped templates by sheet/header name, exact
`template_cells`, label-adjacent writes and DXF layer/text replacement,
preserving everything else. Direct deliverable creation is hard-blocked on
zip/binary tasks, including script and shell bypasses.

Numbers are never trusted. Every key result must carry an `expression`
over cited inputs, a unit and a `dimension_expr`; code recomputes it with a
safe AST evaluator (the same engine as the zero-token `calc` tool, with SI
↔ imperial conversions), auto-corrects values disagreeing by >0.5%, and
flags unknown units or dimension mismatches. Traceability is gated: each
result cites the exact input file and locator it was read from plus its
method; assumed constants are rejected. The same named number must agree
across key results, tables, template cells and calculation lines — a
conflict rejects the emit, forces a corrections-only re-emit (merged by
identity/label, so a correction actually replaces the wrong entry), blocks
finishing, and overrides a verifier PASS. If the budget dies anyway,
packaging auto-resolves conflicts to the canonical verified key result and
regenerates affected files. Generic per-discipline checklists (load
combinations, drainage, feeder sizing, HVAC loads) give method hints,
never answers; there is no task-specific branching and no grader reading.

## Cross-Model Generalizability

The same harness, unchanged except context budget and call caps, ran
against four models from three families: Gemma 4 26B, Qwen3-14B,
`gemini-3.5-flash-lite` and `gemini-3.8-flash`, all through one
OpenAI-compatible interface with tool calling. Portability failures were
instructive: Gemini 3 `thought_signature` must be echoed (streaming
dropped it; fixed by preserving `extra_content`, non-streaming); small-
context self-hosted models died under frontier-sized history trims;
free-tier quota (429) and demand (503) ended stronger-model attempts
before emit. We cannot honestly claim a score comparison — all but one
attempt scored 0.0 (best flash-lite 0.1081, emergency-spillway-check), for the layered
reasons above — but the harness absorbed each
model's failure mode with configuration and gates, not rewrites. That is
the generalizability evidence we have, and it is also why the declared
model matters: published dev results put Neon at 0.599 on an efficient
harness, roughly double cheaper tiers, and prize ranks follow mean score
among Pareto-frontier systems. Our gates target exactly what a weak model
got wrong and a strong one should get right: cited inputs, recomputed
expressions, template fidelity, cross-file consistency.

## Efficiency & Scaling

Cost is token usage at list prices, cached reads included, so context
resending dominates. Levers: tool-result caps (bash/read/MCP 6k/8k/6k
chars), history trimming that drops oldest tool results first, a stable
system prompt with append-only history so prompt caching can hit,
per-phase call budgets reserving verifier/fix turns (planner is capped
hard — it once burned 30 worker calls exploring and produced a thin zip),
the zero-token calculator, and early stop when the verifier passes and
deliverables verify on disk. Figure 2 is deliberately unflattering: score
stayed at or near 0.0 from ~170k to ~652k input tokens per attempt
(best then 0.0143), so more tokens on
a weak dev model bought completeness (zip 5.6 KB → ~26 KB, completeness
gate PASS, verified=5, traceable=5/5), not score. The plateau we expect on
Neon is set by verifier PASS, not the clock; scaling headroom is the
budget split — worker turns for exploration and a second richer emit,
verifier/fix reserved — rather than longer single contexts.

![Figure 2 — score vs cost](figures/fig2-score-vs-cost.png)

## Limitations & Reproducibility

Dev scores are low (non-zero on flash-lite:
`roof-deck-design` 0.0143, `landscape-sheet-revision` 0.0260,
`footing-settlement-verification` 0.0323,
`les-mesh-resolution` 0.0366, `fill-compaction-acceptance`
0.0556, `backfeed-energization-reply` 0.0656,
`emergency-spillway-check` 0.1081, `solar-witness-test-package`
0.0149 and `solar-supplemental-review` 0.1299; the other 19
exported tasks scored 0.0), cross-model score evidence is
missing, and committed `artifacts/` cover 28 of 29 dev tasks
(only `data-center-site-model` still exports empty)
(exported by `eval/run.py` on the personal flash-lite model above;
trajectory omitted) — attempts were single-task, budget-capped and
quota-limited, so Stage 1 evidence is weaker than the design. Remaining risk is engineering value correctness
against hidden checks, which only the declared model can settle. The
repository contains `submission.yaml` (Neon), `serve.py`, `harness.py`,
key-free tests covering protocol, generators, templates, gates and
packaging, figure-generation code, and research/design notes logging every
attempt above. License: Apache-2.0.
