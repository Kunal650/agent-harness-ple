# Submission checklist — Dost Engineering Harness

Status 2026-12-29. Nothing submitted. Kunal reviews and clicks submit
himself. Target 4 Jan 2027, hard deadline 6 Jan 2027 05:29 IST.

## Ready

- [x] Final writeup `WRITEUP.md` — 1,263 words (limit 2,000), rubric
      sections: Insight & Failure Analysis, Engineering Reasoning,
      Cross-Model Generalizability, Efficiency & Scaling, Limitations.
- [x] Figure 1 architecture — `figures/fig1-architecture.png`
- [x] Figure 2 score-vs-cost — `figures/fig2-score-vs-cost.png`
- [x] Figure 3 dev failure breakdown — `figures/fig3-failure-breakdown.png`
- [x] Cover — `cover.png` (1600x900)
- [x] Figures reproducible: `python3 writeup/make_figures.py`
      (sanitized aggregates from DESIGN.md only, no task content)
- [x] `submission.yaml` declares `google-cloud/gemini-4-neon`;
      kit validate PASS (pinned kit 5cf736f, 2026-12-24):
      `ok: dost-engineering-harness, google-cloud/gemini-4-neon
      (Gemini 4 Neon); egress none`
- [x] Tests ALL PASS (`python3 tests/test_harness.py`), incl. conflict
      gate + packaging canonical auto-resolve.
- [x] Apache-2.0 LICENSE at repo root; serve.py/harness.py present.

## Blockers / before submit

- [x] **artifacts/ exported + committed (28 of 29 tasks)** — run
      51539474796 (2026-12-24, wind-diaphragm-shear, budget40,
      gemini-3.5-flash-lite personal key, score 0.0): eval/run.py
      export, trajectory.json removed before upload (optional, never
      graded, holds prompts), secret scan clean, in-job kit review
      "24 of 29 dev tasks usable, 5 missing" after
      2026-12-28 exports (2026-12-29 retry of the 5 missing tasks
      exported empty again, eval exit 1, nothing merged; clone-fix
      test run 52459529544 trial ran but grader DNS-failed, still
      24/29) (warning, not refused; kit-real verifies).
      Committed: manifest.json + final_message.md + submission.zip
      24,917B. Kit layout files (.gitignore/.gitattributes) were
      dropped by upload-artifact hidden-file default in this run;
      workflow fixed (include-hidden-files) for the next export,
      which should also add more dev tasks (each missing task = 0).
- [ ] Full `kit check` on final commit (needs Docker + model proxy;
      kit-real mock workflow re-run after artifacts commit).
      ready=false expected: local copy declares mock model and
      artifacts cover 28/29 with personal-model manifest (2027-01-01 exports added solar-supplemental-review 0.12987 after runner disk-free fix + solar-witness-test-package 0.014925; data-center-site-model still exports empty files=0, not merged).
- [ ] Final commit SHA (40-char) + repo URL into Kaggle Project Links
      at submit time — SHA must match the reviewed final commit, so
      record it after the last push, not before.
- [ ] Paste WRITEUP.md into Kaggle Writeup, attach cover + 3 figures,
      confirm word count in the editor.
- [ ] Kunal final review + submit click (his step only).
