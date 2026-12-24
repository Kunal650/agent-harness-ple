# Submission checklist — Dost Engineering Harness

Status 2026-12-24. Nothing submitted. Kunal reviews and clicks submit
himself. Target 4 Jan 2027, hard deadline 6 Jan 2027 05:29 IST.

## Ready

- [x] Final writeup `WRITEUP.md` — 1,180 words (limit 2,000), rubric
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

- [ ] **artifacts/ missing** — kit artifacts check 2026-12-24:
      REFUSED, 0 of 29 dev tasks usable, 29 missing. Needs a dev run
      that exports artifacts (`eval/run.py` writes artifacts/), then
      commit unpacked artifacts/ (<=512 MiB, <=10,000 files, no
      LFS/symlinks). Do not fabricate placeholder artifacts.
- [ ] Full `kit check` on final commit (needs Docker + model proxy;
      last full pass was kit-real mock run 50993317764). Re-run after
      artifacts exist; ready=false until artifacts present.
- [ ] Final commit SHA (40-char) + repo URL into Kaggle Project Links
      at submit time — SHA must match the reviewed final commit, so
      record it after the last push, not before.
- [ ] Paste WRITEUP.md into Kaggle Writeup, attach cover + 3 figures,
      confirm word count in the editor.
- [ ] Kunal final review + submit click (his step only).
