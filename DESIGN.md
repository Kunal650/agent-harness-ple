# Design — Dost Engineering Harness (PLE entry)

Goal: maximise Stage 1 writeup score (gate: top 100 of ~394 teams) and, if through,
Stage 2 mean score on the performance–cost Pareto frontier (qualify ≥0.138).
Frontier native harnesses score ~0.48–0.51; a disciplined cheap-model harness that
always delivers files + done, never crashes, and controls context cost is the play.
Zero budget: no paid APIs locally; evaluator supplies model key in Stage 2.

## Model choice (provisional, revisit after cost formula + dev runs)

`google-cloud/gemini-3.8-flash` — cheapest strong tier, automatic prompt caching
(no cache-mark bookkeeping like Claude), 1M-class context, tool calling, and the
kit's own `minimal` sample defaults to it. Pareto ranking rewards low cost at equal
score; Opus/Neon likely score higher but at many× token price. Cross-model rubric
(15 pts) needs a second model on dev set anyway — plan Flash vs one open-weight
(glm-5.2 or gpt-oss-120b) comparison if a free local path exists.
Reasoning effort: `high` for planner/verifier turns, `medium` for worker bulk turns
(cost lever; ablate on dev set for Efficiency rubric).

## Architecture (3 roles, fresh contexts — plan-verify pattern, own implementation)

1. **Planner** (read-only tools: bash/read/mcp-list): read instruction twice, inventory
   workdir (find + file types + sizes), extract deliverables table (exact paths,
   formats, units, code clauses), inputs map, method per deliverable, verification
   checks. Writes plan to task workdir `_plan.md` via worker later (planner itself
   read-only). Budget ≤8% of task time or 25 model calls.
2. **Worker** (all tools): executes plan in small verified steps. Rules baked into
   prompt: write an initial deliverable early (skeleton with correct path/format),
   then refine; every number via `calc` tool or a script file (never mental math);
   state units in every intermediate; keep a `_notes.md` assumption/constraint
   register; re-read deliverable spec before final write. Budget: until 22% time left.
3. **Verifier** (read-only, fresh context: instruction + plan + worker summary only):
   independently checks deliverable existence/paths/formats, re-derives 3–5 key
   numbers with calc, checks hard constraints + units + sign conventions, returns
   PASS or numbered issues. Fix rounds ≤2, each ≤10% time. Verifier never sees worker
   reasoning (avoids rubber-stamping).

## Tools exposed to model

- `bash` — exec in task container (timeout param, output truncated head+tail 30 KB
  to model; full output stays in container files).
- `read_file` / `write_file` — base64 protocol, text decoded for model, binary noted
  by size/type (never dump binary into context).
- `calc` — LOCAL safe AST evaluator (no eval()): arithmetic, powers, sqrt/log/trig,
  min/max, unit conversions (length/force/pressure/flow/power/energy, SI↔imperial).
  Returns value + unit note. Kills arithmetic/unit slips, zero token cost.
- `mcp_call` — http frame to declared MCP server (JSON-RPC tools/call); `mcp_list`
  with schema truncation (names + 1-line descriptions first, full schema on demand —
  tools/list can exceed 500 KB).

## Context & cost control (Pareto lever)

- Tool results capped (bash 30 KB, read 60 KB, MCP 30 KB) with "truncated, grep for
  more" hints; model instructed to grep/head instead of cat.
- History trimming: when estimated tokens > 180k, drop oldest tool results first
  (keep system, plan, last 12 turns verbatim), insert summary stub.
- Cache-friendly: stable system prompt first, append-only history (no edits to past
  messages), so Gemini automatic caching hits.
- Call budget: planner 25 / worker 220 / verifier 30 / fix 60 model calls per task;
  usage frames reported after every call; log cost-proxy (tokens) per phase.
- Early-stop: if verifier PASS and deliverables verified on disk, done immediately —
  do not burn remaining 6 h.

## Safety / robustness

- Always send `done` before deadline: hard wrap-up at T-240 s (final summary from
  notes), cancel handler sends done instantly. Crash guard: any exception → attempt
  done with partial summary (files on disk still grade).
- Deliverable-first: skeleton files written in first worker steps; if time dies,
  something gradable exists.
- Retry model 429/5xx/timeout ×4 exponential backoff; 400 → strip optional params
  (reasoning_effort/max_tokens) once, then fail phase gracefully to next role.
- No task-specific branching, no grader/artifact reading (fair play). Generic
  discipline prompts per discipline keyword (structural/civil/electrical/mechanical
  checklists: load combos & code clauses; grading/drainage/utilities; feeder sizing,
  voltage drop, ampacity; HVAC loads, flow/pressure, clash checks) — method hints,
  not answers.
- Answer formatting: deliverables exactly as instructed; final_message = file list +
  method + key results + assumptions (judge reads it).

## Failure modes targeted (from rubric + samples)

Misread drawing callout → planner inventories every input file, verifier re-checks
numbers against sources. Wrong code clause → constraint register with clause cites.
Unit errors → calc tool + unit stated per intermediate. Stopping early → deliverable
checklist must be all-ticked before done. Context blow-up → caps + trimming.
Timeout/no-done (score 0) → wrap-up guard + cancel handler. Malformed frames →
single JSON builder, ids monotonic.

## Ablations planned for writeup (Efficiency + Insight rubrics)

A0 worker-only · A1 +planner · A2 +verifier · A3 +calc tool · A4 reasoning medium vs
high · A5 context caps on/off. Run on dev subset first (cost/time), full 29 for final
artifacts. Each ablation: score, tokens, calls, runtime → score-vs-cost plot.

## Plan to deadline (today 22 Dec → submit target 4 Jan, hard 6 Jan 05:29 IST)

- 22 Dec: research + design + scaffold + mock tests (this phase).
- 23 Dec: verify cost formula/discussion FAQ; solve ₹0 local model path (free tier /
  local open-weight / Kaggle GPU) + Docker/uv; HF gated dataset access (Kunal if needed).
- 24–26 Dec: kit check smoke pass; run 3–5 dev tasks; fix protocol/MCP issues.
- 27–30 Dec: full dev run model A; ablations on subset; failure analysis notes.
- 31 Dec–1 Jan: second-model dev run (cross-model table); prompt/checklist fixes.
- 2 Jan: final full dev run → artifacts/; kit check + kit artifacts pass.
- 3 Jan: writeup ≤2,000 words + 3 figures + cover; GitHub repo create/push (Kunal
  approves; public or private+ple-submission app), commit SHA.
- 4 Jan: Kunal reviews, submits Kaggle Writeup himself. Buffer 5 Jan.
Kunal-only: HF access if gated, GitHub repo/push approval, final submit click,
any login/OTP. PetFinder Feb window untouched.

## Phase 2 update (2026-12-22 verification)

- **Declared model changed: gemini-3.8-flash → gemini-4-neon.** Prize ranks by
  mean score among Pareto-frontier systems; Neon dev 0.599 (best) at
  $7.18/task on an efficient harness vs Flash 0.303/$2.06 — Flash cannot
  contend. Hydrogen (0.502/$3.64) fallback. kit validate PASS with Neon.
  Reasoning effort: Neon supports xhigh (leaderboard used XHIGH); planner/
  verifier xhigh, worker high — ablate cost.
- **Artifacts model contradiction resolved:** any local/open/personal model
  allowed for artifacts/ if documented; staff explicitly approved self-hosted
  Gemma on own Kaggle GPU + tunnel, kit running locally. Free Gemini API
  (~20 req/day) is not viable; do not send dev content to free tier
  (training-use terms).
- **Dev-run venue:** this VM NO-GO (no Docker, ~7.8 GB shared RAM vs 16.25 GB
  eval slot). Plan A: GitHub Actions public repo (Docker, 4 vCPU/16 GB,
  6 h/job, matrix per task; secrets for HF_TOKEN + model key; test 1 task for
  world-image disk first). Model served from Kaggle T4x2 (Gemma 4 26B or
  gpt-oss-120b quantized, llama-server + auth gate + tunnel) — expect weak dev
  scores (~0.04–0.13); writeup leads with harness discipline, failure analysis,
  cost control, cross-model table (two open models), honest framing.
- **Kunal steps (critical path, do early):** 1) HF account: accept gated
  dataset terms/request access + create read token. 2) Approve GitHub public
  repo creation (harness visible; needed for free Actions) — or accept no dev
  artifacts. 3) Kaggle GPU session for model hosting when runs start.
  4) Final submit click by 4 Jan target.
- Revised order: HF access → GH repo + Actions smoke (kit check 1 job) →
  Kaggle model server + tunnel → 3–5 dev tasks → full 29 (matrix) → second
  model subset → artifacts import + kit artifacts → writeup/figures → submit.
  If GH disk test fails: fallback = kit check only + writeup without full dev
  artifacts (Stage 1 gate risk high) — decide by 27 Dec.

## Phase 3 update (2026-12-22 dev-smoke)

Mock pipeline validated in GitHub Actions (run 50992826888 PASS): Docker
serve container + stub model + synthetic evaluator, full protocol frames,
deliverables written, verifier PASS, usage reported. Not a score.
Next real step: Kunal approval to run pinned google-research/ple kit code in
Actions with HF_TOKEN secret, plus a Kaggle GPU model-hosting session
(Gemma/gpt-oss + gate + tunnel) overlapping the Actions dev job; smallest
checks-graded dev task first, logs sanitized, no public artifact uploads
from gated data. Fallback decision 27 Dec if approval/hosting not ready.

## Phase 4 update (2026-12-22 kit-real PASS)

Official kit check passes end-to-end with mock endpoint (run 50993317764):
build/model/listen/smoke/mcp PASS, artifacts WARN (none yet). Harness
protocol is evaluator-compatible. Remaining for real dev artifacts:
1. Kaggle GPU notebook session (Kunal starts, ~30 GPU h/week quota):
   serve Gemma 4 26B-it or gpt-oss-120b quantized (GGUF Q4) via
   llama-server OpenAI-compatible on T4x2, auth gate (random bearer key
   generated in-session, stored as GitHub secret MODEL_API_KEY by Kunal),
   encrypted tunnel (cloudflared/ngrok free) exposing https URL.
   Notebook must stay running during Actions job; plan 2-3 h overlap
   windows, smallest checks-graded dev task first (~30-60 min), then
   matrix batches. Judge endpoint = same model (documented).
2. Actions eval workflow (next build): pinned kit, HF_TOKEN +
   MODEL_API_KEY secrets, entry copy openai-compatible/<model> +
   --model-base-url <tunnel>/v1, eval/run.py single task, sanitized
   summary only, artifacts downloaded in-job and committed only as
   competition requires (no public log upload of task content).
3. Kunal steps: start Kaggle GPU session + tunnel when asked (one
   session at a time), paste tunnel URL + key into GitHub secrets
   (never chat), final submit click target 4 Jan.
Fallback 27 Dec unchanged.

## First real dev run (2026-12-22)
- eval-dev run 51002918852: PASS pipeline, 19m11s, model endpoint health HTTP 200 via tunnel (Gemma 26B Kaggle GPU).
- Task wind-diaphragm-shear trials=1: status ok, score 0.0. Pipeline/harness/protocol validated end-to-end; score zero as expected weak dev model / first attempt — failure analysis needed from in-job logs design (sanitized only, no gated content retained).
- Next: improve harness prompts/deliverable discipline, run 3-5 dev tasks while model session alive, then ablations.

## Dev runs 2-3 + root cause (2026-12-22)
- Run 51007879050 (wind/seismic/roof-deck, trials=1): all score 0.0, each seconds=139, no deliverables captured. Fixes before: min tool calls + continue nudges, deterministic deliverable existence check, sanitized diagnostics (scores/file sizes/log counts only).
- Diagnostic rerun 51010390784 wind: agentlog root cause = model call HTTP 502 Bad Gateway after retries, model_calls=0, elapsed 135s of 21600s limit. Deliverable is output/submission.zip (xlsx/dxf/pdf/md inside) — zip discipline added. max_tokens 32000->8192, 502 payload-shrink retry, chat health check added.
- Run 51012044863: models+chat health both HTTP 502 — Kaggle model session/tunnel DEAD. Score 0.0 again, model_calls=0. Kunal must restart Kaggle notebook session and update MODEL_BASE_URL/MODEL_API_KEY secrets before more dev runs.
- Failure breakdown for writeup figures: 4 dev attempts, all score 0, all model-endpoint 502 (not engineering quality), 0 tool calls, 0 deliverables. Pipeline/protocol/grading validated; model serving is the blocker.

## Restarted session run (2026-12-22)
- Run 51015045506 wind: health models+chat HTTP 200, model_calls=13, in_tok=221878, elapsed 1075s, then model call 502, score 0.0, no deliverable. Root cause: context trim 720k chars (~180k tok) overflowed 64k dev-model ctx / server died mid-task.
- Fix da652f7: trim default 160k chars, 502 retry trims to 80k, max_tokens 4096. Tests pass.
- Retry run 51019431824: health models+chat HTTP 502, model_calls=0, score 0.0 — session/tunnel already dead. Notebook hardened: ctx 32k, 1 slot, keep-alive auto-restarts llama-server (same key/port). Kunal must restart notebook + update secrets again; then rerun wind, then batch.

## Hardened notebook run (2026-12-22)
- Run 51021826304 wind: health models+chat HTTP 200, model_calls=10, in_tok=71933, elapsed 388s, then 502, score 0.0, no deliverable zip. Root cause: trim 160k chars (~40k tok) still exceeds hardened notebook 32k ctx.
- Fix b29812d: trim 70k chars (~18k tok), tool caps 12k/16k/12k, 502 shrink to 35k. Tests pass. Not yet live-verified.
- Retry 51024320760: health models+chat HTTP 502, model_calls=0, score 0.0 — session/tunnel dead again despite auto-restart. Kunal restart + secret update needed before batch; verify wind deliverable/model_calls sustained first.

## Final restart run + dev-run STOP decision (2026-12-22)
- Secrets updated 09:58 UTC. Run 51028338487 wind trials=1: health models+chat HTTP 200, model_calls=13, in_tok=115356, out_tok=8787, elapsed_s=613, then model call HTTP 502 after retries, score 0.0, status ok, 13m52s job. Deliverables: only capture.json + final_message.md, no submission.zip.
- Pattern across restarts: session sustains ~10-13 calls / ~6-18 min then tunnel/server dies (502), despite context trim fixes (70k chars) and notebook auto-restart. Blocker is model serving stability, not protocol/harness (kit-real PASS, mock PASS, grading pipeline validated).
- DECISION: stop Kaggle-GPU dev runs. Do NOT ask Kunal to restart again. Fallback writeup plan:
  1. Writeup framed on design + failure analysis: context-overflow deaths, 502 serving instability, deliverable-first discipline, cost/context control, mock + kit-check evidence, sanitized dev attempt table (all score 0, model_calls/tokens/elapsed).
  2. Figures: architecture, score-vs-cost (dev attempts + published model prices/Neon rationale), failure breakdown (502/context/no-deliverable counts).
  3. Artifacts: submit harness code + mock/kit artifacts honestly labelled; document dev model mismatch per rules. Stage 1 gate risk high, stated plainly.
  4. Remaining: writeup ≤2000 words, 3 figures, cover, final kit validate, Kunal review + submit target 4 Jan. No more model-hosting restarts unless Kunal himself offers.

## Kunal-requested retry run (2026-12-22)
- Secrets updated 10:37 UTC. Run 51036088000 wind-diaphragm-shear trials=1: health models+chat HTTP 200, job success 17m12s, model_calls=13, in_tok=174240, out_tok=8581, elapsed_s=813, then model call HTTP 502 after retries, score 0.0, status ok. Deliverables only capture.json + final_message.md, no submission.zip.
- No batch run (sustained+deliverable condition failed). Pattern unchanged: ~13 calls then tunnel/server 502. Fallback writeup plan stands; no further restarts unless Kunal offers.

## Small-model variant (2026-12-22, Kunal chose "chhota model try karo")
- Dev model switched Gemma 4 26B-A4B Q4 (16.8 GB, 2xT4 split, died ~13
  calls/502 every restart) -> Qwen3-14B Q4_K_M (9.0 GB official Qwen
  GGUF), ONE T4 (CUDA_VISIBLE_DEVICES=0, no split), 64k ctx via YaRN
  x2 (--rope-scaling yarn --rope-scale 2 --yarn-orig-ctx 32768),
  q4_0 KV (~2.7 GB) => ~12-13 GB of 16 GB, headroom = stability fix.
  Qwen3-14B picked over Qwen2.5-Coder-14B (native 32k GGUF ctx, older)
  and Gemma 12B (weaker tool calling): strong tool/agent/coding/math.
- Notebook: both tunnels started + health-checked (localhost.run
  primary, no 524 cap; cloudflared quick tunnel fallback), working
  URL printed; keep-alive 2-min checks, server auto-restart same
  key/port. Fresh API key printed once. eval-dev model/judge name
  updated gemma-4-26b-it -> qwen3-14b. Declared model stays Neon.
- Next: Kunal restarts notebook session, updates MODEL_BASE_URL /
  MODEL_API_KEY secrets, says done; rerun wind, batch only if
  sustained + deliverable.

## Qwen3-14B small-model run (2026-12-22)
- Secrets updated 12:01-12:02 UTC. Run 51052420859 wind-diaphragm-shear trials=1: health models+chat HTTP 200, job success 12m26s, score 0.0 status ok.
- Diagnostics: model_calls=0, in_tok=0, out_tok=0, elapsed_s=442, model call HTTP 502 after retries; deliverables only capture.json + final_message.md, no submission.zip.
- No batch (sustained+deliverable condition failed). Smaller model did not fix serving: health probe passes, first real harness call 502s. Blocker remains tunnel/server payload stability, not protocol/harness.

## Gemini free API dev path (2026-12-22, Kunal: "kuch to kro")
- Tunnel serving abandoned after repeated 502 deaths (Gemma 26B, Qwen3-14B).
  New dev model source: Kunal's personal FREE Gemini API key (secret
  GEMINI_API_KEY), OpenAI-compatible endpoint
  https://generativelanguage.googleapis.com/v1beta/openai, documented
  personal-model artifacts per rules. Judge = same model.
- Model choice: default gemini-3.5-flash-lite (~500 req/day, 15 RPM free)
  NOT gemini-3.8-flash/gemini-4-hydrogen (~20/day, 5 RPM — one task +
  judge + retries exhausts the day). Workflow input can switch model.
- Guardrails: harness attempts cap <=18/task (retries count), pacing
  4.5s Lite / 13s Flash, streaming SSE, max_tokens 4096, context
  shrink 45k chars before first send, 429 Retry-After backoff.
  Phase budgets at cap: planner 3 / worker 11 / verifier 2 / fix 2.
- Trade-off flagged to Kunal: free-tier content may be used by Google
  to improve products; no billing to enable. Declared Stage-2 model
  remains google-cloud/gemini-4-neon.

## Gemini API dev runs 2026-12-22
- Run 51056114374 flash-lite budget18: health 200, HTTP400 thought_signature missing (streaming dropped it), score 0.
- Fix: error-body capture, progressive param strip, chat probe, preserve extra_content, non-streaming.
- Run 51059241989 budget18: model_calls=14 tool_calls=15 writes=0 budget exhausted, score 0.
- Budget raised 60 then 80 (flash-lite free ~500/day), write-force nudge + required tool choice, deterministic zip packaging.
- Runs 51060806234/51065819592/51067864746: model_calls 55/58/71, writes 5/0/3, bash=0, no submission.zip packaged, score 0 each. Blocker now deliverable discipline/path, not serving/quota (no 429).
- Next: packaging search deliverable filenames anywhere; stronger model or fewer planner calls; do not burn quota same-day.

## Packaging fix + run 51070980962 (2026-12-22)
- Fix 8faad5b: package_script searches whole workdir (cwd/workdir//app/
  /filesystem) for exact deliverable basenames (newest, input/reference
  excluded), copies to output/, builds+verifies submission.zip
  (namelist/testzip), fallback fresh extension files. Write-path
  normalization to output/<basename> for zip tasks. Planner budget
  8->4 calls, force write/bash after 4 read-only calls (was 10),
  worker prompt canonical output/<filename> first. Tests pass incl.
  wrong-path packaging.
- Run 51070980962 wind budget60 flash-lite: job success 9m3s,
  phase_calls planner4/worker42/verifier3/fix3, model_calls=57,
  elapsed 308s, PACKAGED output/submission.zip with all 5 internal
  files, missing=[], bad=None. Score still 0.0.
- Likely cause: zip staged at /filesystem/output (exec cwd) while
  instruction candidate path is /filesystem/<task>/output/
  submission.zip. Fix after run: stage into EVERY candidate zip
  directory from instruction + output/ + workdir/output. Unit-tested,
  NOT yet live-verified (one-run quota care). Next run should confirm
  grader-visible zip location before more quota burn.

## Candidate-dir zip staging live run 51073311817 (2026-12-22)
- Fix c0a52fe live-verified for LOCATION: run 51073311817 wind
  budget45 flash-lite, job success ~8m52s, health/probe 200.
  phase_calls planner4/worker35/verifier3, model_calls=44,
  in_tok=594953 out_tok=6655 elapsed 236s, budget exhausted.
- PACKAGED zip at grader candidate path
  /filesystem/<task>/output/submission.zip (19643B, captured in
  artifacts + deliverables), all 5 internal files, missing=[],
  bad=None. Score STILL 0.0 status ok.
- Location hypothesis refuted: zip is grader-visible with correct
  internal names, so zero is now content/format quality (write_file=0,
  bash=0 in trajectory counts; packaged files likely placeholder or
  invalid xlsx/pdf/dxf the checks reject). No batch run (score=0 gate).
- Next lever is deliverable CONTENT validity: deterministic generators
  for xlsx/pdf/dxf/md from extracted numbers, or stronger model;
  more zip-path fixes will not move score.

## Deterministic deliverable generators (2026-12-22)
- Diagnosis from run 51073311817: zip location/names solved, score 0 =>
  content/format validity. Weak models hand-writing xlsx/pdf/dxf as text
  produce invalid placeholders.
- Fix: new `emit_deliverables` tool — model emits structured JSON spec
  (title/summary/key_results/sections/calculations/tables[{file,sheet,
  columns,rows}]/drawing{lines,texts}/assumptions), code generates
  valid files: xlsx via stdlib zip+XML (numeric cells numeric,
  openpyxl-verified), minimal multi-page PDF, ASCII DXF LINE/TEXT,
  md/csv/json. Spec saved to output/_spec.json; force-write logic and
  worker prompts now steer to emit_deliverables, never hand-write binary.
- Packaging validates every wanted file (parse-level: xlsx zip+sheet
  XML+cells, pdf header/EOF/page-text, dxf ENTITIES/EOF/entities, text
  length) and deterministically REPAIRS invalid/missing/tiny files from
  _spec.json, else harvested md/txt notes (markdown tables parsed).
  Generator source is embedded into the in-container packaging script.
- Tests ALL PASS incl. mock-spec generation for all 5 wind deliverables,
  invalid-placeholder repair end-to-end, emit tool protocol.
- NO eval run after this fix on 2026-12-22: flash-lite free quota
  (~500/day) already ~490 requests used by today's runs. Next: one run
  wind budget<=40 on fresh quota (2026-12-23), check VALID/REPAIRED
  packaging lines + score; batch only if score>0.

## Deterministic generators live run 51252507269 (2026-12-23)
- Fresh-quota run on restored original first-account GEMINI_API_KEY (Kunal confirmed 2026-12-22 "Pehli key wapas secret mein daal di"; other-account key NOT used). wind-diaphragm-shear trials=1, model_source=gemini-api, gemini-3.5-flash-lite, call_budget=40. Job success 6m53s, health models+chat probe HTTP 200.
- Diagnostics: phase_calls planner4/worker30/verifier3/fix3, model_calls=40 (budget exhausted), in_tok=468810, out_tok=5250, elapsed_s=176, task seconds=180, status ok, score STILL 0.0.
- Packaging: REPAIR lateral_schedule.xlsx missing -> VALID lateral_schedule.xlsx xlsx ok (generator/repair path live-verified for that file). submission.zip staged at grader candidate path but only 5643B (vs 19643B all-5-files zip in run 51073311817), so deliverable set/content was incomplete/thin; no batch run (score=0 gate).
- Next lever: force emit_deliverables earlier / reserve budget for emit+verify (worker burned 30 calls exploring), ensure all 5 deliverables generated from spec before budget end, richer numeric content. Do not burn more quota same-day without a code change.

## Early-emit gate run 51256380686 (2026-12-23)
- Fix f6f047a: force emit_deliverables only-tool by worker tool-call 8
  (old force_write excluded emit from offered tools), second richer
  emit forced +12 tool calls / low budget, thin spec re-emit +6,
  worker cannot finish before 2 emits on zip/binary tasks, budgets
  reserve planner3/verifier4/fix8 at cap60 (worker43), spec_richness
  minimums (key_results>=5, sections>=3, calculations>=5,
  assumptions>=3, >=5-row >=3-col table per spreadsheet, drawing
  lines>=6/texts>=3 for dxf), packaging COMPLETENESS gate +
  zip_bytes + SPEC_RICHNESS log. Tests pass incl. forced-emit mock.
- Run 51256380686 wind budget60 flash-lite original key: health/probe
  200, job success 27m46s, task seconds=1428, status ok, score STILL
  0.0. submission.zip grader-visible 7238B (up from 5643B), _spec.json
  emitted early (~minute 5), packaging VALID lateral_schedule.xlsx.
  Trajectory tool_calls=56. Late phase hit HTTP 429 quota exceeded
  (judge+retries share free quota; tokens input 8.84M/cache 6.23M/
  output 304k reported). No batch (score=0 gate).
- Diagnosis: early emit + completeness mechanics work; remaining
  blocker is deliverable CONTENT fidelity — task ships templates
  (xlsx/dxf) whose exact sheet/column/layer structure generic
  generated files likely fail. Next lever: template-aware generation
  (fill template sheets/headers, preserve DXF structure) and lower
  budget/quota burn, not more packaging/emit forcing.

## Template-aware deliverable generation (2026-12-23, no eval run)
- Diagnosis from run 51256380686 (score 0, zip 7238B, late 429):
  emit mechanics solved; generic generated files likely fail shipped
  template sheet/header/layer structure. Quota exhausted that day,
  so NO eval run with this change; next run on fresh quota.
- Discovery: discover_templates() searches workdir/input/reference/
  template dirs for xlsx/dxf matching wanted deliverables (exact
  basename/stem/template scoring); output/ and fresh model-written
  files are never templates. Pre-solve container scan returns
  STRUCTURE ONLY (sheet names, capped headers/labels, dims, formula
  counts; DXF layers/entity counts/capped TEXT labels) injected into
  planner/worker prompts; logs carry counts only.
- XLSX fill: tables matched to sheets by name, columns mapped to
  template headers by name (order-independent), rows written under
  header row; template_cells [{file,sheet,cell|label,value,dx,dy}]
  exact/adjacent-to-label writes; key_results beside matching labels
  as fallback. All other workbook parts preserved byte-for-byte
  (styles/merges/custom parts), sheetData+dimension swapped in
  original XML, calcChain dropped, fullCalcOnLoad set.
- DXF fill: template preserved verbatim, drawing.replace_texts swaps
  placeholder TEXT, spec lines/texts appended inside ENTITIES with
  per-entity layer (lines [x1,y1,x2,y2,label,layer], texts
  [x,y,text,layer]).
- Both emit_deliverables (reads template via transport) and
  packaging (embedded source, TEMPLATE/TEMPLATE_FAIL sanitized log)
  prefer template-filled files; any failure falls back to generic
  generated files, then validate/repair as before.
- Token burn cuts: tool output caps bash/read/mcp 12k/16k/12k ->
  6k/8k/6k chars, context cap default 70k -> 45k chars (workflow
  36k), workflow max_tokens 4096 -> 3072, call_budget default
  80 -> 40 (judge+retries share free quota; run 51256380686 hit 429).
- Tests ALL PASS incl. synthetic templates: xlsx header-name mapping
  + label/direct cells + custom-part preservation + calcChain drop,
  dxf layer/text preservation + placeholder swap, discovery excludes
  output/, packaging TEMPLATE fill end-to-end, emit template +
  missing-template generic fallback. Not live-verified (quota).

## Template-aware live run 51514254370 (2026-12-24)
- Fresh-quota run on original first-account GEMINI_API_KEY secret only
  (other-account key NOT used): wind-diaphragm-shear trials=1,
  gemini-3.5-flash-lite, call_budget=40. Job success 9m28s,
  health models+chat probe HTTP 200, no 429.
- Diagnostics: phase_calls planner3/worker25/verifier4/fix6,
  model_calls=40 (budget exhausted), in_tok=370374, out_tok=17962,
  traj tool_calls=71, emit=1. Score STILL 0.0 status ok.
- Template path live-verified partially: templates found for all 3
  templated deliverables (2 xlsx + 1 dxf). TEMPLATE fill succeeded
  for constraint_register.xlsx (filled_bytes=5139, VALID xlsx);
  lateral_schedule.xlsx VALID 10091B; calculations.pdf VALID 5588B;
  design_basis.md VALID 3417B.
- Failure: TEMPLATE_FAIL diaphragm_plan.dxf ValueError -> generic
  repair dxf only 193B, COMPLETENESS FAIL (diaphragm_plan.dxf:tiny193).
  submission.zip grader-visible 17651B (up from 7238B), all 5 files,
  missing=[], bad=None — zip completeness solved, dxf content not.
- No batch run (score=0 gate). Next lever: fix DXF template-fill
  ValueError (preserve 36KB template entities; generic tiny dxf likely
  fails drawing checks), then one fresh-quota wind run budget<=40.
  Do not burn more quota same-day without that code change + tests.

## DXF template-fill fix + run 51516613922 (2026-12-24)
- Fix 179da8f: fill_dxf_template no longer raises on empty/
  unmappable spec drawing (run 51514254370 TEMPLATE_FAIL ->
  tiny193B generic dxf). Now: robust _dxf_pairs resync (blank
  lines/CRLF/stray lines), tolerant spec parsing (dict/list/
  numeric-string lines+texts, list replace pairs, top-level
  aliases), empty drawing -> template preserved + title/key-result
  TEXT stamped below existing text, no spec -> template verbatim,
  fill_from_template falls back to valid template verbatim,
  CRLF-tolerant dxf validation. Edge tests added; ALL PASS.
- Run 51516613922 wind budget40 flash-lite original key: job
  success 7m23s, phase_calls planner3/worker20/verifier4/fix6,
  model_calls=40 budget exhausted, in_tok=347137 out_tok=14186,
  traj tool_calls=63 write_file=18 emit=0. Score STILL 0.0.
- DXF live-fixed: diaphragm_plan.dxf 34350B VALID (template
  preserved, was 193B), all 5 files VALID, COMPLETENESS PASS
  (first time), zip grader-visible 26128B missing=[] (was 17651B).
- No batch (score=0 gate). Mechanics now complete end-to-end;
  remaining blocker is engineering CONTENT correctness vs checks
  (values/columns/labels), not format/packaging/template.

## Engineering correctness gate (2026-12-24, no eval run)
- Context: run 51516613922 COMPLETENESS PASS, zip 26128B, score 0.
  Mechanics/template/packaging solved; content correctness is the
  blocker. No run with this change (quota care); next run fresh quota.
- Mandatory calc verification: every key_result must carry
  `expression` (arithmetic over cited inputs) + unit +
  `dimension_expr`. correctness_report() recomputes via safe AST
  eval on emit and in packaging (CORRECTNESS log line, counts only);
  values disagreeing >0.5% are auto-corrected to the computed value
  before file generation; missing/bad expression = unverified and
  blocks the richness gate, forcing a corrections re-emit.
- Unit/dimension checks: parse_unit() compound units (kN/m, kip/ft,
  kN*m, kip-ft, lb/ft2, m3/s, in^2) -> dimension vectors; unknown
  unit or dimension_expr != result unit flagged. lb treated as lbf
  (engineering psf/line-load convention).
- Cross-file consistency: spec_consistency() flags same named number
  disagreeing across key_results / table rows / template_cells /
  calculations lines, so xlsx/md/pdf/dxf cannot contradict each other.
- Template label semantics: synonym/abbreviation label matching
  (collector=drag strut, diaphragm=deck, governing=max, shear=
  lateral...) in label-cell lookup, sheet pick and header mapping,
  threshold 0.5 to avoid wrong fills.
- Verifier checklist: deterministic verifier_checklist() from
  instruction (deliverables, templates, must/limit requirements)
  + calc/unit/cross-file/semantic items; verifier prompt requires
  PASS only if every item passes; deterministic correctness summary
  injected into verifier context.
- Second emit = corrections only: merge_spec() merges delta over
  first spec (key_results/sections/tables/template_cells by
  identity); omitted parts preserved, thin correction cannot regress.
- Tests ALL PASS incl. correctness gate (correction, unverified,
  dimension/unit, conflicts), semantic template fill, corrections
  merge emit, checklist; packaging CORRECTNESS line verified locally.
- Next run plan (fresh quota, original key only): ONE wind run
  gemini-3.5-flash-lite call_budget=40; success signals =
  CORRECTNESS ok=True verified>=5 conflicts=0 in packaging log and
  first score >0. If correctness passes but score stays 0, content
  depth/model strength is next: one stronger-model run
  (gemini-3.8-flash, budget <=18, quota-aware) rather than more
  mechanics. Batch only if score >0.

## Correctness-gate run 51518655115 (2026-12-24)
- Wind budget40 flash-lite original key only: job success 8m36s,
  health/probe HTTP 200, phase_calls planner3/worker17/verifier4/
  fix6, model_calls=38 budget exhausted, in_tok=251595
  out_tok=2711, traj tool_calls=57 write_file=12 emit=0. Score 0.0.
- CORRECTNESS ok=True but verified=0 corrected=0 unverified=0
  conflicts=0: vacuous pass — model never called emit_deliverables,
  so no key_results existed to verify. Correctness gate NOT
  meaningfully exercised.
- Regression vs 51516613922: TEMPLATE_FAIL both xlsx ValueError ->
  generic thin files (1648B/1650B), calculations.pdf tiny586,
  design_basis.md 271B, COMPLETENESS FAIL, zip 9966B (was 26128B
  COMPLETENESS PASS). DXF template preserved 36647B VALID.
- No batch (score=0 gate). Root cause: flash-lite ignored forced
  emit path this run / wrote thin files directly; correctness
  machinery cannot verify content that is never emitted.
- Stronger-model plan: ONE wind run gemini-3.8-flash budget<=18
  (free ~20/day, quota-aware, original key) to test whether a
  stronger model emits a rich spec + passes correctness with
  verified>=5; alternatively hard-block write_file for deliverable
  filenames so emit is the only path. Do not repeat flash-lite
  budget40 unchanged.

## Emit hard-block + template preserve (2026-12-24, before stronger run)
- Context: correctness run 51518655115 emit=0 write_file=12,
  TEMPLATE_FAIL both xlsx, COMPLETENESS FAIL, zip 9966B regression.
- Hard-block: on zip/binary tasks write_file/bash cannot create any
  deliverable basename, submission.zip or _spec.json (incl. script
  bodies / bash redirection, cp/mv/tee/touch/zip, python write
  patterns); blocked call returns emit instruction, counted in
  diagnostics (emit_calls/blocked_writes). Reading/checking files
  and _notes.md stay legal; plain-text-only tasks unaffected.
  emit_deliverables is now the only creation path.
- Early forced emit: first emit forced by worker tool-call 4 (was 8)
  with specific-function tool_choice + emit-only tools; fix phase
  forces immediately if no emit ever happened; 400-retry keeps
  tool_choice on first retry, downgrades to "required" only second.
- Template xlsx robust fallback: empty spec -> template verbatim;
  unmappable spec -> title/summary/key-results/calculations stamped
  below existing content; malformed spec types / bad dx-dy never
  raise; fill_from_template returns valid template verbatim on ANY
  fill exception (was: ValueError propagated -> thin generic).
- Stronger-model budget: cap<=20 split planner2/worker10/verifier2/
  fix3 at cap18 (worker was 6 turns) for gemini-3.8-flash run.
- Tests ALL PASS incl. new hard-block/template-fallback/budget18
  test and updated early-emit (force at 4, specific tool_choice).
- Next: ONE wind run gemini-3.8-flash budget<=18 original key only,
  quota-aware; watch emit_calls>0, CORRECTNESS verified>=5,
  COMPLETENESS PASS, score. No batch unless score>0.

## Stronger-model run 51520878698 (2026-12-24)
- Kunal: run stronger model today, quota full. Wind trials=1
  gemini-3.8-flash call_budget=18, original first-account key only.
  Job success 32m37s, models+chat probe HTTP 200 (probe ~5m45s).
- Score STILL 0.0 status ok. traj tool_calls=6 write_file=0 emit=0:
  model endpoint HTTP 503 high-demand after planner exploration,
  harness recovered and packaged deterministically. Emit/correctness
  not exercised (CORRECTNESS verified=0 vacuous again) - this time
  serving availability, not model bypass: hard-block held (write=0).
- Template preserve live-verified: all 3 templates VALID at template
  sizes, pdf/md repaired, COMPLETENESS PASS. Zip grader-visible but
  oversized (2.69MB, packaging fallback swept extra files) - content
  absent, so no score. Fix packaging sweep before next run.
- No batch (score=0 gate, quota care: 503 retries burn attempts).
  Next: retry stronger flash on fresh quota / lower demand, or
  flash-lite budget40 with hard-block (emit now unavoidable).

## Packaging zip whitelist + flash-lite run 51526309887 (2026-12-24)
- Fix 74796a5: packaging fallback extension sweep could leak extra
  files into submission.zip (run 51520878698 zip 2.69MB). Found set
  is now pruned to exact wanted deliverables before staging
  (EXTRA_DROPPED count logged, names not logged); staging iterates
  wanted only; _spec.json excluded (grader exact internal names).
  New test_package_zip_whitelist_no_sweep; ALL TESTS PASS.
- Run 51526309887 wind budget40 gemini-3.5-flash-lite original
  first-account key only (secret timestamp unchanged): job success
  8m31s, health/probe HTTP 200, phase_calls planner3/worker15/
  verifier4/fix6, model_calls=34, in_tok=235931 out_tok=15854,
  emit_calls=2 blocked_writes=0, traj tool_calls=45 write_file=12.
  Score STILL 0.0.
- Whitelist live-verified: PACKAGED exactly the 5 deliverables,
  missing=[], zip_bytes=19875 (was 2.69MB oversized sweep).
- CORRECTNESS ok=True verified=0 (emitted spec carried no
  verifiable key_results); COMPLETENESS FAIL only
  calculations.pdf tiny586 (repair-generated PDF below own 700B
  tiny threshold; design_basis.md 271B). Content depth remains
  blocker, not packaging.
- No batch (score=0 gate). Next: richer spec enforcement
  (key_results with expressions, pdf/md minimum content) or
  stronger flash retry on fresh quota/lower demand.

## Spec depth gate + run 51528897532 (2026-12-24)
- Fix e151add: richness counts DEPTH not items (>=5 key_results
  WITH name/value/unit/expression, >=3 sections >=120-char bodies
  + >=600 section chars, >=5 substantive calculations + >=400
  chars, >=3 substantive assumptions, summary>=160, document
  text>=2500 for pdf/md, >=5 filled rows per spreadsheet). Thin
  emit accepted=false/status incomplete_rejected with exact
  missing fields (provisional files kept), agent cannot finish
  on a rejected spec, re-emit forced within 3 tool calls.
  Correctness verified<5 is an issue (no vacuous ok=True
  verified=0). Generated pdf/md carry a structured document
  record (summary, key results with expressions/sources,
  sections, numbered calculations, tables, assumptions,
  verification record) and always clear floors pdf>=1200B /
  md>=1000 chars; packaging tiny floors raised to match,
  SPEC_RICHNESS logged. Tests ALL PASS incl. depth gate.
- Run 51528897532 wind budget40 flash-lite original key only:
  job success 7m48s, health/probe HTTP 200, score STILL 0.0.
  phase_calls planner3/worker24/verifier4/fix6, model_calls=39
  (budget exhausted), in_tok=386309 out_tok=14024,
  emit_calls=7 blocked_writes=0.
- Depth gate live-verified: CORRECTNESS ok=True verified=5
  corrected=0 unverified=0 conflicts=0; SPEC_RICHNESS rich=True
  (key_results_with_expression 5/5, rich_sections 3,
  section_chars 1204, rich_calculations 6, summary_chars 313,
  spec_text_chars 5199); COMPLETENESS PASS, sizes xlsx 9794/
  5362, dxf 34317, calculations.pdf 6858 (was tiny586),
  design_basis.md 5285 (was 271), zip 24867B exactly 5 files
  missing=[].
- No batch (score=0 gate). Mechanics/depth/template/packaging
  now all pass deterministically; remaining blocker is
  engineering value correctness vs the task checks (right
  inputs/method/template-cell mapping), which a weak dev model
  may simply not reach. Next lever is model strength (stronger
  flash retry fresh quota/lower demand) or input-traceability
  prompting, not more gates.

## Input traceability gate + stronger retry 51530729497 (2026-12-24)
- Fix af381ba: run 51528897532 passed every deterministic gate
  (verified=5, richness rich, completeness PASS) yet scored 0 -
  expressions recomputed but INPUTS were not traceable. Now
  richness requires >=5 key_results_traceable: source citing
  exact input file + locator read from (sheet/cell/label/clause/
  page), method naming formula/clause, no assumed constants;
  plus >=3 template_cells_exact (file+sheet+cell|label) when a
  spreadsheet is wanted. Prompts/tool/verifier updated: read
  every input/template before first emit. Tests ALL PASS incl.
  test_input_traceability_gate.
- Run 51530729497 wind gemini-3.8-flash budget18 original
  first-account key only: job success 29m38s, models+chat probe
  HTTP 200 (probe ~5m47s), score STILL 0.0 status ok,
  seconds=1168. Model call HTTP 429 quota exceeded after
  retries (stronger flash free quota already burned by earlier
  same-day stronger run); traj tool_calls=2 emit=0, spec empty,
  CORRECTNESS ok=False verified=0, SPEC_RICHNESS rich=False
  (traceable 0, template_cells_exact 0). Zip 21504B packaged
  deterministically from templates. Traceability gate NOT
  exercised - serving/quota, not gate failure.
- No retry (429; do not burn). Next: fresh-quota stronger flash
  budget<=18 OR flash-lite budget40 (traceability gate now
  forces cited inputs on the model that actually emits).

## Flash-lite traceability run 51535673176 (2026-12-24)
- Run wind budget40 gemini-3.5-flash-lite original first-account
  key only (secret updated_at unchanged 2026-12-22T14:21:25Z):
  job success 9m5s, models+chat probe HTTP 200, score STILL
  0.0 status ok, seconds=260. phase_calls planner3/worker20/
  verifier4/fix6, model_calls=40 budget exhausted,
  in_tok=365128 out_tok=35892, emit_calls=4 blocked_writes=0.
- Traceability gate live-exercised and passed structurally:
  SPEC_RICHNESS rich=True, key_results=5,
  key_results_traceable=5, template_cells_exact=4,
  key_results_with_expression=5, rich_sections=3,
  section_chars=1423, rich_calculations=7.
- CORRECTNESS ok=False verified=5 corrected=0 unverified=0
  unit_issues=0 dimension_issues=0 conflicts=1: expressions
  recompute and inputs are cited, but one cross-file number
  conflict remains. COMPLETENESS PASS, all 5 VALID, sizes
  xlsx 9791/5390, dxf 33911, pdf 8576, md 6643, zip 25679B
  exactly 5 files missing=[].
- No batch (score=0 gate). Remaining blocker is engineering
  value/method correctness vs task checks plus resolving the
  single cross-file conflict before finish; traceability alone
  does not make cited inputs/method right.

## Conflict gate hardening + writeup pack (2026-12-24, no eval run)
- Context: traceability run 51535673176 conflicts=1 survived 4 emits
  to packaging. Root cause found: merge_spec unioned calculation
  lines, so a corrections line was appended beside the conflicting
  line it meant to fix and could never clear the conflict.
- Fix: merge_spec calculations replace by left-hand-side label;
  conflict rejects emit with canonical-value instruction, forces
  corrections emit immediately (no 3-call grace), blocks finish
  regardless of nudge cap, and deterministic conflicts override a
  verifier PASS into a fix round. Packaging last resort:
  resolve_conflicts() canonises table/template_cells/calculation
  values to the expression-verified key_result (unverified results
  never canonised), logs CONFLICTS_RESOLVED count only, and
  regenerates non-template files so no file keeps the losing
  number. Tests ALL PASS incl. emit reject->corrections accept and
  packaging end-to-end (resolved=2, conflicts=0, md regenerated).
- Writeup pack in writeup/: WRITEUP.md final 1,180 words (rubric
  sections), fig1 architecture / fig2 score-vs-cost / fig3 failure
  breakdown + cover.png, reproducible make_figures.py (sanitized
  aggregates only), SUBMIT-CHECKLIST.md.
- Kit validate PASS Neon (pinned kit 5cf736f, local, no Docker):
  ok dost-engineering-harness google-cloud/gemini-4-neon egress
  none. Kit artifacts REFUSED: 0/29 dev tasks, no artifacts/ folder
  - honest blocker, needs an artifacts-exporting dev run before
  submit; no placeholder artifacts fabricated. Nothing submitted.

## Artifacts-export run 51539474796 (2026-12-24)
- eval-dev gained export_artifacts input: eval/run.py without
  --no-export writes artifacts/ into the entry copy; sanitize step
  deletes trajectory.json (optional, never graded, holds prompts),
  secret-pattern scan, in-job `kit artifacts` review, uploads only
  sanitized artifacts/ (1-day retention) for commit. Root .gitignore
  no longer ignores artifacts/ (kit refuses that).
- Run: wind-diaphragm-shear budget40 gemini-3.5-flash-lite original
  first-account key only, job success ~9m, score STILL 0.0.
  phase planner3/worker25/verifier4, model_calls=37 budget
  exhausted, emit_calls=10, COMPLETENESS PASS, zip 24917B exactly
  5 files. SPEC_RICHNESS rich=False this run (depth short) yet
  completeness passed via packaging.
- Kit review in-job: artifacts/ 1 of 29 dev tasks usable, 28
  missing (warning, NOT refused; was REFUSED 0/29 before).
  Committed artifacts/: manifest.json (model_api
  openai-compatible/gemini-3.5-flash-lite, documented personal
  model), wind final_message.md 1059B, submission.zip 24917B.
  No trajectory committed. Upload dropped kit layout hidden files
  (.gitignore/.gitattributes); workflow fixed include-hidden-files
  for next export. Next: more dev tasks exported the same way
  (subset runs merge into artifacts/), stronger flash fresh quota,
  kit-real re-run on committed repo, Kunal submit target 4 Jan.

## Artifacts export x2 (2026-12-24)
- mv-conveyance-study (electrical, checks) run 51543010331 budget40
  flash-lite original key: score 0.0, emit_calls=7, model_calls=38,
  SPEC_RICHNESS rich=True (16 traceable key_results), COMPLETENESS
  PASS, zip 21702B. In-job kit artifacts 2/29 usable.
- cooling-water-flush-plan (mechanical, checks) run 51545061507
  budget40 flash-lite: score 0.0, emit_calls=7, model_calls=36,
  zip 2838B (thin), some HTTP 429 retries late. In-job 2/29
  (entry had wind+cooling; mv not yet committed).
- Merged both sanitized exports + manifest union (3 tasks),
  trajectory absent, secret scan clean, layout hidden files restored.
  Artifacts now 3/29 usable expected; kit-real verify on commit.

## Stronger flash fresh-quota run 51726816225 (2026-12-25)
- Wind trials=1 gemini-3.8-flash call_budget=18, original
  first-account GEMINI_API_KEY only (secret updated_at unchanged
  2026-12-22T14:21:25Z; other-account key NOT used). Job success
  15m28s, models+chat probe HTTP 200 (probe ~50s).
- Score STILL 0.0 status ok, seconds=512. Model call HTTP 503
  high-demand after retries killed the run early: traj tool_calls=3
  bash=0 write_file=0 emit=0, SPEC_RICHNESS rich=False
  key_results=0 traceable=0 template_cells_exact=0,
  CONFLICTS_RESOLVED count=0. Emit/traceable/verified/conflicts
  gates NOT exercised - serving availability again, not gate
  failure; hard-block held (write_file=0).
- Deterministic packaging still produced grader-visible
  submission.zip 21504B (template-preserved set) and final_message
  446B. Exported artifact NOT committed: it would replace the
  richer flash-lite wind artifact with an empty-spec template zip.
  In-job kit artifacts review on merged set: 3 of 29 usable,
  26 missing (warning only).
- No retry (503 stop rule, quota care), no batch (score=0 gate).
  Stronger flash free tier has now failed serving-side 3/3
  attempts (503, 429, 503); flash-lite remains the only model that
  actually emits. Next evidence path: more flash-lite dev tasks
  exported for artifacts coverage, or stronger retry only on a
  later fresh-quota/low-demand window. Submit target 4 Jan,
  Kunal reviews/submits.

## Artifacts export x3 (2026-12-25) — first non-zero dev score
- Sequential budget40 flash-lite export runs, original first-account
  key only (secret updated_at unchanged 2026-12-22T14:21:25Z), no 429:
  frame-extension-method (Civil, checks) run 51729153631 score 0.0,
  emit_calls=10, model_calls=37, SPEC_RICHNESS rich=True (6 traceable
  key_results), COMPLETENESS PASS, zip 9839B.
  data-hall-device-takeoff (Electrical, checks) run 51730548095
  score 0.0, emit_calls=8, model_calls=33, COMPLETENESS PASS,
  zip 4015B.
  roof-deck-design (Structural, checks) run 51732115412 score
  **0.014286** — first non-zero dev score; emit_calls=10,
  model_calls=37, zip 15855B, COMPLETENESS FAIL only
  roof_deck_plan.dxf:tiny193 (generic DXF, no template preserved).
- Merged 3 sanitized exports + manifest union: artifacts now 6/29
  dev tasks, trajectory absent, secret scan clean. Kit-real verify
  on commit. Next: more exports same way + DXF generic-size floor,
  stronger retry low-demand only, Kunal submit target 4 Jan.

## Generic DXF floor + artifacts export x3 (2026-12-25)
- Fix 188a06f: roof-deck run 51732115412 scored 0.014286 but
  COMPLETENESS FAIL roof_deck_plan.dxf:tiny193 (1-2 spec entities,
  no template preserved -> 193B generic DXF). Generic DXF is now
  always a rich sheet: spec geometry (tolerant _spec_drawing
  extraction) + double frame, grid + labels, dimension lines with
  span labels, endpoint markers, layer table, title block and a
  notes/key-results schedule derived from the spec (geometry-free
  specs labelled SCHEMATIC). Empty/one-line/rich specs generate
  7.1KB/5.5KB/6.1KB with 32-41 LINE + 17-22 TEXT entities.
  Packaging dxf tiny floor 250 -> 1000B, with template-filled DXF
  exempt (template fidelity beats size). Tests ALL PASS incl.
  packaging repair of a tiny valid DXF to >=2500B + COMPLETENESS
  PASS.
- Sequential budget40 flash-lite export runs, original
  first-account key only (secret updated_at unchanged
  2026-12-22T14:21:25Z), no 429:
  seismic-diaphragm-shear (Structural, checks) run 51736207404
  score 0.0, emit_calls=9, model_calls=39, in_tok=410302,
  SPEC_RICHNESS rich=False (key_results=0), zip 19054B.
  division-26-specifications (Electrical, checks) run
  51737518845 score 0.0, emit_calls=9, model_calls=37,
  in_tok=382539, rich=False (key_results=0), zip 1810B (thin).
  heat-rejection-life-cycle-cost (Mechanical, checks) run
  51739047079 score 0.0, emit_calls=16, model_calls=39,
  in_tok=651917, SPEC_RICHNESS rich=True (5 traceable
  key_results, template_cells_exact=7), COMPLETENESS PASS with
  CT_SCHEDULE_P.dxf 12277B (DXF floor live-verified), zip 8223B.
- Merged 3 sanitized exports + manifest union: artifacts now
  9/29 dev tasks, trajectory absent, secret scan clean. Kit-real
  verify on commit. Next: more exports same way (each missing =
  0; remaining checks tasks include data-center-site-model,
  data-hall-mep-routing(+offset), lv-cable-sizing), stronger
  retry low-demand only, Kunal submit target 4 Jan.

## Artifacts export x3 (2026-12-25, second batch)
- Sequential budget40 flash-lite export runs, original first-account
  key only (secret updated_at unchanged 2026-12-22T14:21:25Z), no 429:
  data-center-site-model run 51742487361 score 0.0, emit_calls=7,
  model_calls=39, in_tok=286437 — artifact EMPTY (final_message
  only, no deliverable files), not merged.
  data-hall-mep-routing run 51743577810 score 0.0, emit_calls=9,
  model_calls=36, in_tok=269604, usable (solution.py deliverable).
  lv-cable-sizing run 51744641683 score 0.0, emit_calls=7,
  model_calls=37, in_tok=386577, usable (submission.zip).
- Merged 2 usable sanitized exports + manifest union: artifacts now
  11/29 dev tasks, trajectory absent, secret scan clean. Kit-real
  verify on commit. Next: more exports same way (each missing = 0),
  stronger retry low-demand only, Kunal submit target 4 Jan.

## Artifacts export x1 (2026-12-25, third batch) — quota stop
- fire-test-validation-memo run 51746703376 budget40 flash-lite
  export, original first-account key only (secret updated_at
  unchanged 2026-12-22T14:21:25Z): job success 22m8s, score 0.0,
  seconds=1067, traj tool_calls=26 write_file=4 emit=0. Late-phase
  HTTP 429 quota exceeded after retries — daily flash-lite quota
  reached, so the planned second export (foundation-strategy) was
  NOT run (stop-on-429 rule).
- Merged sanitized export + manifest union: artifacts now 12/29
  dev tasks, trajectory absent, secret scan clean. In-job kit
  artifacts review: 12 of 29 usable, 17 missing. Kit-real verify
  on commit. Next: more exports on fresh quota, Kunal submit
  target 4 Jan.

## Artifacts export x6 (2026-12-26) — 17/29, two new non-zero scores
- Sequential budget40 flash-lite export runs, original first-account
  key only (secret updated_at unchanged 2026-12-22T14:21:25Z), no
  HTTP 429/503 in sanitized summaries:
  foundation-strategy run 51898717505 score 0.0, emit_calls=10,
  model_calls=37, usable (submission.zip).
  data-hall-mep-routing-offset run 51899954876 score 0.0,
  emit_calls=9, model_calls=40, usable (solution.py).
  eor-review-corrections run 51900834668 score 0.0, emit_calls=9,
  model_calls=36 — grader failed (in-grader judge unavailable after
  3 gradings, ~117m job), export had no task entry/files, NOT merged.
  landscape-sheet-revision run 51913127587 score **0.025974**,
  emit_calls=3, model_calls=38, usable.
  engineers-estimate-check run 51914211719 score 0.0,
  model_calls=34, usable (3 files).
  footing-settlement-verification run 51916958597 score
  **0.032258**, emit_calls=5, model_calls=39, usable (3 files).
- Merged 5 usable sanitized exports + manifest union: artifacts now
  17/29 dev tasks, trajectory absent, secret scan clean, layout
  hidden files present. Non-zero dev scores now roof-deck-design
  0.014286, landscape-sheet-revision 0.025974,
  footing-settlement-verification 0.032258; rest 0.0. Kit-real
  verify on commit. Next: more exports on fresh quota (each missing
  = 0), Kunal submit target 4 Jan.

## Artifacts export x6 (2026-12-27) — 20/29, best score 0.108108
- Sequential budget40 flash-lite export runs, original first-account
  key only (secret updated_at unchanged 2026-12-22T14:21:25Z), no
  HTTP 429/503:
  solar-supplemental-review run 52058755930 FAILED runner disk-full
  (No space left on device), no artifact, not merged.
  solar-witness-test-package run 52064176440 success but export
  empty (in-job 17/29, no new task entry), not merged.
  fire-solve-convergence run 52068893851 score 0.0, emit_calls=9,
  model_calls=40, usable (2 files).
  les-mesh-resolution run 52071361860 score **0.036585**,
  emit_calls=10, model_calls=40, usable (2 files; download timed
  out once, re-downloaded).
  fill-compaction-acceptance run 52073720451 success but export
  empty (in-job 17/29), not merged.
  emergency-spillway-check run 52080618732 score **0.108108** —
  best dev score yet, usable (3 files).
- Merged 3 usable sanitized exports + manifest union: artifacts now
  20/29 dev tasks, trajectory absent, secret scan clean, layout
  hidden files present. Non-zero dev scores: roof-deck-design
  0.014286, landscape-sheet-revision 0.025974,
  footing-settlement-verification 0.032258, les-mesh-resolution
  0.036585, emergency-spillway-check 0.108108; rest 0.0.
  Kit-real verify on commit. Missing 9: backfeed-energization-reply,
  data-center-site-model, eor-review-corrections,
  fill-compaction-acceptance, permission-to-operate-memo,
  pre-application-capacity-response, shoring-design-verification,
  solar-supplemental-review, solar-witness-test-package.
  Next: more exports on fresh quota, Kunal submit target 4 Jan.

## Artifacts export x6 (2026-12-28) — 24/29, backfeed 0.065574
- Sequential budget40 flash-lite export runs, original first-account
  key only (secret updated_at unchanged 2026-12-22T14:21:25Z,
  re-verified before resume dispatch), no HTTP 429/503:
  backfeed-energization-reply run 52226633767 score **0.065574**
  (second-best dev score), emit_calls=8, model_calls=37, usable
  (105 files; app-state export).
  permission-to-operate-memo run 52233654674 score 0.0,
  emit_calls=5, model_calls=39, usable (105 files).
  pre-application-capacity-response run 52239892954 score 0.0,
  emit_calls=7, model_calls=28, usable (107 files).
  shoring-design-verification run 52246587562 score 0.0,
  emit_calls=3, model_calls=34, usable (2 files).
  solar-supplemental-review run 52249302490 FAILED during the dev
  task step (runner lost, no artifact/summary; same task disk-failed
  2026-12-27), not merged.
  data-center-site-model run 52257448020 score 0.0, emit_calls=6,
  model_calls=40 — export empty (files=0), not merged.
- Merged 4 usable sanitized exports + manifest union: artifacts now
  24/29 dev tasks, trajectory absent, secret scan clean, layout
  hidden files present. Non-zero dev scores: roof-deck-design
  0.014286, landscape-sheet-revision 0.025974,
  footing-settlement-verification 0.032258, les-mesh-resolution
  0.036585, backfeed-energization-reply 0.065574,
  emergency-spillway-check 0.108108; rest 0.0.
  Kit-real verify on commit. Missing 5: data-center-site-model,
  eor-review-corrections, fill-compaction-acceptance,
  solar-supplemental-review, solar-witness-test-package.
  Next: more exports on fresh quota, Kunal submit target 4 Jan.
- Kit-real run 52259770322 on f2023ed: validate PASS, artifacts
  review PASS (24 ok incl. three ~8.7-8.9MiB app-state exports,
  5 missing), but kit build FAILED twice (attempts 1-2):
  "could not copy the repository's git history for the build
  (git clone took longer than 300 s)". Previous kit-real at
  20/29 (e77583e) passed; the three large app-state artifact
  exports are the main change. Needs investigation before
  submit (clone timeout vs artifact size) — do not assume
  submit-ready until kit build+check pass again.

## Kit build clone timeout fixed (2026-12-28)
- Kit-real build failed twice at 24/29: kit's staged partial clone
  (`--filter=blob:none`) from actions/checkout's default shallow
  (fetch-depth 1) checkout hangs >300s once large app-state
  artifacts exist. Diagnosed on-runner: plain/full clone 0.5s,
  staged clone from shallow checkout >120s, staged clone from
  full-depth checkout 0.03s. Fix: kit-real checkout fetch-depth 0
  (also matches how the server clones). Artifacts unchanged
  (24/29, app-state deliverables preserved, no LFS); added
  `.gitattributes` `artifacts/** -delta` to keep pack generation
  cheap. Diagnostic workflow removed after use.
- Verified: kit-real run 52267896467 PASS end-to-end (validate,
  artifacts review 24/29, build, kit check mock) on commit 4a66fc7.

## Artifacts export x5 (2026-12-29) — still 24/29, all 5 missing empty
- Sequential budget40 flash-lite export runs, original first-account
  key only (secret updated_at unchanged 2026-12-22T14:21:25Z), health/
  probe HTTP 200, no HTTP 429/503 in sanitized summaries:
  fill-compaction-acceptance run 52451291023,
  solar-witness-test-package run 52452204398,
  data-center-site-model run 52453338611,
  solar-supplemental-review run 52454148227,
  eor-review-corrections run 52455297710.
- Every run: job success in ~6-8 min but eval exit code 1, no
  results.json, no reward, export contained no new task entry/files
  (in-job kit artifacts review stayed "24 of 29 dev tasks usable,
  5 missing"). Nothing merged; artifacts unchanged at 24/29,
  trajectory absent, secret scan clean in-job.
- Non-zero dev scores unchanged: roof-deck-design 0.014286,
  landscape-sheet-revision 0.025974,
  footing-settlement-verification 0.032258, les-mesh-resolution
  0.036585, backfeed-energization-reply 0.065574,
  emergency-spillway-check 0.108108; other 18 exported tasks 0.0.
  Missing 5 unchanged: data-center-site-model,
  eor-review-corrections, fill-compaction-acceptance,
  solar-supplemental-review, solar-witness-test-package.
- Next: retry the same 5 on fresh quota (daily job to 2027-01-03),
  kit-real verify on this commit, Kunal submit target 4 Jan,
  deadline 6 Jan 05:29 IST. Nothing submitted.

## Empty-export diagnosis (2026-12-29)
- All 5 missing tasks died pre-trial: eval exit 1, no results.json, no
  agentlog/trajectory/files in sanitized summary, log fail=1, disk 86G
  free, probe HTTP 200, durations 5.2-7.6 min. Mixed grading types
  (checks IFC, checks-judge zip, rubric dirs) — not deliverable/judge.
- Cause: eval-dev checkout was still shallow (fetch-depth default 1);
  kit build partial-clones the entry repo and that clone hangs >300s
  (GIT_SEC) from a shallow checkout once artifacts/ is large — same
  failure fixed in kit-real 2026-12-28, never applied to eval-dev.
  Artifacts grew 20->24/29 with three ~8.7-8.9MiB app-state exports
  on 2026-12-28; every 2026-12-29 run then died at the 300s clone.
- Fix: eval-dev checkout fetch-depth 0 + sanitized infra-phrase lines
  in the summary (kit/docker/disk/judge phrases only, paths stripped)
  so pre-trial deaths are diagnosable. Guard test
  tests/test_workflows.py. One test export to verify.

## Clone-fix test export (2026-12-29, run 52459529544)
- fill-compaction-acceptance test export after eval-dev fetch-depth 0:
  job success 55m19s, trial actually ran (207s, emit_calls=6,
  model_calls=35, deliverables present) — pre-trial clone hang fixed.
- But grader failed all 3 gradings: APIConnectionError / temporary
  DNS name-resolution failure reaching the judge endpoint; score 0.0
  with no measurement, eval exit 1. Exported manifest unchanged
  (24 tasks, no fill-compaction entry/files), so nothing merged;
  artifacts stay 24/29, trajectory absent, secret scan clean in-job.
- Next: retry the 5 missing tasks on fresh quota (daily job to
  2027-01-03); judge DNS failure is transient infra, not harness.
  Kit-real verify on this commit. Nothing submitted.

## Artifacts export x5 (2026-12-30) — 26/29, fill-compaction 0.055556
- Sequential budget40 flash-lite export runs, original first-account
  key only (secret updated_at unchanged 2026-12-22T14:21:25Z), no
  HTTP 429/503 in sanitized summaries:
  fill-compaction-acceptance run 52681512145 score **0.055556**,
  emit_calls=6, model_calls=37, usable (4 files).
  solar-witness-test-package run 52684353676 success 46m32s but
  export empty (in-job 24/29), not merged.
  data-center-site-model run 52692840592 score 0.0, files=0 empty,
  not merged.
  solar-supplemental-review run 52693807958 job FAILED, no artifact
  to download, not merged.
  eor-review-corrections run 52700335231 score 0.0, usable
  (submission.zip).
- Merged 2 usable sanitized exports + manifest union: artifacts now
  26/29 dev tasks, trajectory absent, secret scan clean. Non-zero
  dev scores: roof-deck-design 0.014286, landscape-sheet-revision
  0.025974, footing-settlement-verification 0.032258,
  les-mesh-resolution 0.036585, fill-compaction-acceptance
  0.055556, backfeed-energization-reply 0.065574,
  emergency-spillway-check 0.108108; other 19 exported tasks 0.0.
  Missing 3: data-center-site-model, solar-supplemental-review,
  solar-witness-test-package. Writeup/checklist updated to 26/29.
  Kit-real verify on this commit. Next: retry the 3 missing on
  fresh quota (daily job to 2027-01-03), Kunal submit target 4 Jan,
  deadline 6 Jan 05:29 IST. Nothing submitted.

## Artifacts export x3 (2026-12-31) — still 26/29, no usable merge
- Sequential budget40 flash-lite export runs for the 3 missing tasks,
  original first-account key only (secret updated_at unchanged
  2026-12-22T14:21:25Z), no HTTP 429/503 in sanitized summaries:
  data-center-site-model run 52903708847 score 0.0, emit_calls=7,
  model_calls=40 budget exhausted, export empty (files=0,
  final_message only; in-job kit review 26 of 29 usable, 1 empty,
  2 missing), not merged.
  solar-supplemental-review run 52904450100 job FAILED after ~49m:
  runner "No space left on device", no artifact to download,
  not merged (same task disk-failed 2026-12-27 and 2026-12-30).
  solar-witness-test-package run 52910742328 job success ~47m but
  export empty (manifest still 26 tasks, no task entry/files),
  not merged.
- Nothing merged; artifacts unchanged at 26/29, trajectory absent,
  secret scan clean. Non-zero dev scores unchanged: roof-deck-design
  0.014286, landscape-sheet-revision 0.025974,
  footing-settlement-verification 0.032258, les-mesh-resolution
  0.036585, fill-compaction-acceptance 0.055556,
  backfeed-energization-reply 0.065574, emergency-spillway-check
  0.108108; other 19 exported tasks 0.0. Missing 3 unchanged:
  data-center-site-model, solar-supplemental-review,
  solar-witness-test-package. Writeup/checklist already state 26/29.
  Kit-real verify on this commit. Next: retry the 3 missing on fresh
  quota (daily job to 2027-01-03), Kunal submit target 4 Jan,
  deadline 6 Jan 05:29 IST. Nothing submitted.

## Artifacts export x3 (2027-01-01) — 28/29, solar-supplemental 0.12987
- Runner disk-free step added to eval-dev (86G->116G free; task had
  disk-failed 2026-12-27/30/31). Sequential budget40 flash-lite,
  original first-account key only (secret updated_at unchanged
  2026-12-22T14:21:25Z), health/probe HTTP 200, no 429/503:
  solar-supplemental-review run 53090307070 score **0.12987**
  (new best), usable, merged -> 27/29.
  data-center-site-model run 53096888180 score 0.0, export empty
  (files=0; in-job 27 usable, 1 empty, 1 missing), not merged.
  solar-witness-test-package run 53097780505 score **0.014925**,
  usable, merged -> 28/29 (in-job kit review 28 of 29 usable,
  1 missing).
- Non-zero dev scores (9): roof-deck-design 0.014286,
  solar-witness-test-package 0.014925, landscape-sheet-revision
  0.025974, footing-settlement-verification 0.032258,
  les-mesh-resolution 0.036585, fill-compaction-acceptance
  0.055556, backfeed-energization-reply 0.065574,
  emergency-spillway-check 0.108108, solar-supplemental-review
  0.12987; other 19 exported tasks 0.0. Missing 1:
  data-center-site-model. Trajectory absent, secret scan clean.
  Writeup/checklist updated to 28/29. Kit-real verify on this
  commit. Next: retry data-center on fresh quota (daily job to
  2027-01-03), Kunal submit target 4 Jan, deadline 6 Jan 05:29
  IST. Nothing submitted.

## Artifacts export x1 (2027-01-02) — still 28/29, data-center empty
- Sequential budget40 flash-lite export run for the 1 missing task,
  original first-account key only (secret updated_at unchanged
  2026-12-22T14:21:25Z), health/probe HTTP 200, no 429/503 in
  sanitized summary: data-center-site-model run 53250004177
  score 0.0, emit_calls=4, model_calls=38, budget exhausted,
  export empty (files=0, final_message only), not merged.
- Nothing merged; artifacts unchanged at 28/29, trajectory absent,
  secret scan clean. Non-zero dev scores unchanged (9):
  roof-deck-design 0.014286, solar-witness-test-package 0.014925,
  landscape-sheet-revision 0.025974,
  footing-settlement-verification 0.032258,
  les-mesh-resolution 0.036585, fill-compaction-acceptance
  0.055556, backfeed-energization-reply 0.065574,
  emergency-spillway-check 0.108108, solar-supplemental-review
  0.12987; other 19 exported tasks 0.0. Missing 1:
  data-center-site-model. Writeup/checklist already state 28/29.
  Kit-real verify on this commit. Next: final retry 2027-01-03
  (daily job stops after), Kunal submit target 4 Jan, deadline
  6 Jan 05:29 IST. Nothing submitted.
