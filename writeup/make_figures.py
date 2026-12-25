"""Reproducible writeup figures + cover (sanitized aggregates only).

Data below is transcribed from DESIGN.md/RESEARCH.md run logs:
scores, call/token counts, zip sizes, primary failure layer.
No task content. Run: python3 writeup/make_figures.py
"""
import os
from collections import Counter

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

HERE = os.path.dirname(os.path.abspath(__file__))
FIG = os.path.join(HERE, "figures")
os.makedirs(FIG, exist_ok=True)
INK, ACCENT, MUTED, GOOD = "#1a2332", "#2563eb", "#64748b", "#059669"
plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": INK,
                     "axes.edgecolor": MUTED, "axes.labelcolor": INK,
                     "xtick.color": MUTED, "ytick.color": MUTED})


def box(ax, x, y, w, h, title, body, fc="#eff6ff"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02",
                                fc=fc, ec=ACCENT, lw=1.4))
    ax.text(x + w / 2, y + h - 0.055, title, ha="center", va="top",
            fontsize=11, fontweight="bold")
    ax.text(x + w / 2, y + h - 0.14, body, ha="center", va="top",
            fontsize=8.2, color="#334155", linespacing=1.45)


def arrow(ax, p1, p2):
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle="->",
                                 mutation_scale=15, color=ACCENT, lw=1.6))


def architecture():
    fig, ax = plt.subplots(figsize=(12, 6.4))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    ax.text(0.5, 0.975, "Dost Engineering Harness — architecture",
            ha="center", fontsize=15, fontweight="bold")
    ax.text(0.5, 0.935, "Declared Stage-2 model: google-cloud/gemini-4-neon"
            "  ·  dev: self-hosted / personal free models (documented)",
            ha="center", fontsize=9.5, color=MUTED)
    box(ax, 0.02, 0.62, 0.20, 0.26, "1 · PLANNER (read-only)",
        "inventory inputs +\ntemplates (structure only)\ndeliverables table\nsource locators, method")
    box(ax, 0.27, 0.62, 0.20, 0.26, "2 · WORKER",
        "compute with calc tool\ntraceable source + method\nper key result\nemit by tool-call 4")
    box(ax, 0.52, 0.62, 0.21, 0.26, "3 · EMIT GATE",
        "depth + expression\nrecompute · units/dims\ntraceability · conflicts\nthin/conflicting = REJECTED",
        fc="#fef9c3")
    box(ax, 0.78, 0.62, 0.20, 0.26, "4 · GENERATORS",
        "deterministic xlsx/pdf/\ndxf/md from spec\ntemplate fill preserves\nsheets/headers/layers",
        fc="#ecfdf5")
    box(ax, 0.78, 0.30, 0.20, 0.24, "5 · PACKAGING",
        "exact-name whitelist zip\nevery candidate dir\nvalidate/repair\nconflict auto-resolve",
        fc="#ecfdf5")
    box(ax, 0.52, 0.30, 0.21, 0.24, "6 · VERIFIER (fresh)",
        "checklist item-by-item\nre-derive key numbers\ncross-file consistency\nPASS only if all pass")
    box(ax, 0.27, 0.30, 0.20, 0.24, "7 · FIX (≤2 rounds)",
        "corrections-only emit\nmerge by identity/label\ndeterministic conflict\ngate beats model PASS")
    box(ax, 0.02, 0.30, 0.20, 0.24, "GUARANTEED done",
        "wrap-up + cancel handler\nfinal_message: files,\nmethod, key results,\nassumptions",
        fc="#fdf2f8")
    arrow(ax, (0.22, 0.75), (0.27, 0.75))
    arrow(ax, (0.47, 0.75), (0.52, 0.75))
    arrow(ax, (0.73, 0.75), (0.78, 0.75))
    arrow(ax, (0.88, 0.62), (0.88, 0.54))
    arrow(ax, (0.78, 0.42), (0.73, 0.42))
    arrow(ax, (0.52, 0.42), (0.47, 0.42))
    arrow(ax, (0.37, 0.54), (0.37, 0.62))   # fix loop back to worker
    arrow(ax, (0.27, 0.42), (0.22, 0.42))
    ax.text(0.5, 0.20, "Cost control: tool-result caps · history trimming · "
            "append-only cache-friendly prompts · per-phase call budgets · "
            "zero-token calc · early stop on verifier PASS",
            ha="center", fontsize=9, color="#334155",
            bbox=dict(boxstyle="round,pad=0.45", fc="#f1f5f9", ec=MUTED))
    ax.text(0.5, 0.10, "Direct deliverable writes are hard-blocked on "
            "zip/binary tasks — emit_deliverables is the only creation path.",
            ha="center", fontsize=9, color=MUTED)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "fig1-architecture.png"), dpi=200)
    plt.close(fig)


# Documented dev attempts (DESIGN.md): label, model, in_tokens_k,
# zip_bytes (None = no zip), score, primary failure layer.
ATTEMPTS = [
    ("Gemma tunnel x6", "Gemma 26B", 174, None, 0.0, "Serving / quota"),
    ("Qwen tunnel", "Qwen3-14B", 0, None, 0.0, "Serving / quota"),
    ("flash-lite writes", "flash-lite", None, None, 0.0,
     "Deliverable discipline"),
    ("packaging", "flash-lite", 595, 19643, 0.0, "Content validity"),
    ("generators", "flash-lite", 469, 5643, 0.0,
     "Deliverable discipline"),
    ("early-emit", "flash-lite", None, 7238, 0.0, "Content validity"),
    ("template", "flash-lite", 370, 17651, 0.0, "Template fidelity"),
    ("DXF fix", "flash-lite", 347, 26128, 0.0, "Value correctness"),
    ("correctness vacuous", "flash-lite", 252, 9966, 0.0,
     "Deliverable discipline"),
    ("stronger 503", "3.8-flash", 0, 2690000, 0.0, "Serving / quota"),
    ("whitelist", "flash-lite", 236, 19875, 0.0, "Content validity"),
    ("depth gate", "flash-lite", 386, 24867, 0.0, "Value correctness"),
    ("stronger 429", "3.8-flash", 0, 21504, 0.0, "Serving / quota"),
    ("traceability", "flash-lite", 365, 25679, 0.0,
     "Value correctness"),
    ("frame export", "flash-lite", None, 9839, 0.0,
     "Value correctness"),
    ("takeoff export", "flash-lite", None, 4015, 0.0,
     "Value correctness"),
    ("roof-deck export", "flash-lite", None, 15855, 0.014286,
     "Content validity"),
    ("seismic export", "flash-lite", 410, 19054, 0.0,
     "Deliverable discipline"),
    ("division-26 export", "flash-lite", 383, 1810, 0.0,
     "Deliverable discipline"),
    ("heat-rejection export", "flash-lite", 652, 8223, 0.0,
     "Value correctness"),
]


def score_cost():
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 5.2),
                                 gridspec_kw={"width_ratios": [1, 1.25]})
    pts = [a for a in ATTEMPTS if a[2] is not None]
    a1.scatter([a[2] for a in pts], [a[4] for a in pts], s=70, color=ACCENT,
               zorder=3, label="our dev attempts (weak dev models)")
    a1.axhline(0.599, color=GOOD, ls="--", lw=1.4,
               label="published Neon dev 0.599 (not ours)")
    a1.axhline(0.138, color=MUTED, ls=":", lw=1.4,
               label="Pareto qualify 0.138")
    a1.set_xlabel("input tokens per attempt (thousands, approx.)")
    a1.set_ylabel("dev task score")
    a1.set_ylim(-0.06, 0.72)
    a1.set_title("Score vs cost: near-zero (best 0.0143,\nroof-deck; tokens n/a for that run)", fontweight="bold", fontsize=10)
    a1.legend(fontsize=7.5, loc="center right")
    a1.grid(alpha=0.25)
    labels = [a[0] for a in ATTEMPTS if a[3] and a[3] < 100000]
    zips = [a[3] / 1000 for a in ATTEMPTS if a[3] and a[3] < 100000]
    a2.bar(range(len(zips)), zips, color=ACCENT)
    a2.set_xticks(range(len(labels)))
    a2.set_xticklabels(labels, rotation=38, ha="right", fontsize=7.5)
    a2.set_ylabel("submission.zip (KB)")
    a2.set_title("Deliverable completeness proxy: zip growth\n"
                 "(oversized 2.69 MB sweep excluded; whitelist fixed it)",
                 fontweight="bold", fontsize=10)
    a2.grid(axis="y", alpha=0.25)
    for i, v in enumerate(zips):
        a2.text(i, v + 0.5, f"{v:.0f}", ha="center", fontsize=7.5)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "fig2-score-vs-cost.png"), dpi=200)
    plt.close(fig)


def failures():
    order = ["Serving / quota", "Deliverable discipline",
             "Content validity", "Template fidelity",
             "Value correctness"]
    counts = Counter(a[5] for a in ATTEMPTS)
    # Gemma tunnel x6 is six attempts in one row.
    counts["Serving / quota"] += 5
    fig, ax = plt.subplots(figsize=(10, 4.8))
    vals = [counts[o] for o in order]
    ax.barh(order[::-1], vals[::-1],
            color=["#059669", "#0ea5e9", "#f59e0b", "#f97316",
                   "#dc2626"][::-1])
    for i, v in enumerate(vals[::-1]):
        ax.text(v + 0.15, i, str(v), va="center", fontsize=11,
                fontweight="bold")
    ax.set_xlabel("documented dev attempts by primary failure layer")
    ax.set_title("Failure breakdown: the blocker moved down the stack\n"
                 "serving -> discipline -> validity -> template -> values",
                 fontweight="bold")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "fig3-failure-breakdown.png"), dpi=200)
    plt.close(fig)


def cover():
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1600, 900), INK)
    d = ImageDraw.Draw(img)
    def font(size, bold=False):
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        return ImageFont.truetype(
            f"/usr/share/fonts/truetype/dejavu/{name}", size)
    d.rectangle([0, 760, 1600, 900], fill="#2563eb")
    d.text((90, 150), "Dost Engineering", font=font(92, True),
           fill="white")
    d.text((90, 260), "Harness", font=font(92, True), fill="white")
    d.text((90, 410), "Deliverable-first discipline for long-horizon",
           font=font(40), fill="#cbd5e1")
    d.text((90, 465), "physical-engineering tasks — and what actually broke",
           font=font(40), fill="#cbd5e1")
    d.text((90, 800), "google-cloud/gemini-4-neon  ·  zero-budget dev, "
           "honest zeros", font=font(34, True), fill="white")
    img.save(os.path.join(HERE, "cover.png"))


if __name__ == "__main__":
    architecture(); score_cost(); failures(); cover()
    print("figures + cover written to", FIG)
