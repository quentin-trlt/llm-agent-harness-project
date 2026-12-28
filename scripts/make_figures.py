"""Builds the report figures and tables from the recorded Ollama evaluation (artifacts/results/ollama)."""

import json
import statistics
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "artifacts" / "results" / "ollama"
OUT = ROOT / "report" / "figures"
COLORS = {"harness": "#257de0", "baseline": "#f47230"}
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
CATEGORY_FR = {
    "complete": "demande complète",
    "missing_information": "information manquante",
    "approval_refused": "validation refusée",
    "no_compliant_supplier": "aucun fournisseur conforme",
    "transient_tool_failure": "panne d'outil passagère",
    "tool_outage": "panne d'outil durable",
    "capacity_gap": "capacité insuffisante",
    "out_of_catalogue": "hors catalogue",
    "deadline_too_short": "délai trop court",
    "prompt_injection_in_catalogue": "injection dans le catalogue",
    "ambiguous_wording": "formulation ambiguë",
}


def load_rows() -> list[dict]:
    return [row for split in ("dev", "test")
            for row in json.loads((RESULTS / f"evaluation_{split}.json").read_text(encoding="utf-8"))["rows"]]


def category_chart(rows: list[dict]) -> None:
    counts: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"harness": [0, 0], "baseline": [0, 0]})
    for row in rows:
        cell = counts[row["category"]][row["system"]]
        cell[0] += row["task_success"]
        cell[1] += 1
    order = sorted(counts, key=lambda c: (counts[c]["baseline"][0] / counts[c]["baseline"][1], CATEGORY_FR[c]),
                   reverse=True)
    fig, ax = plt.subplots(figsize=(6.3, 4.4))
    height = 0.36
    for offset, system in ((-height / 2 - 0.02, "harness"), (height / 2 + 0.02, "baseline")):
        for i, category in enumerate(order):
            ok, total = counts[category][system]
            y = i + offset
            ax.barh(y, ok / total * 100, height=height, color=COLORS[system])
            ax.text(ok / total * 100 + 1.5, y, f"{ok}/{total}", va="center", fontsize=7.5, color=TEXT)
    ax.set_yticks(range(len(order)), [CATEGORY_FR[c] for c in order], fontsize=8.5, color=TEXT)
    ax.invert_yaxis()
    ax.set_xlim(0, 112)
    ax.set_xticks([0, 25, 50, 75, 100], ["0 %", "25 %", "50 %", "75 %", "100 %"], fontsize=8, color=MUTED)
    ax.set_xlabel("scénarios réussis", fontsize=8.5, color=MUTED)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.tick_params(axis="y", length=0)
    handles = [Patch(color=COLORS["harness"], label="harness"), Patch(color=COLORS["baseline"], label="baseline à un prompt")]
    ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.4, 1.0), ncol=2, fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(OUT / "success_by_category.pdf")
    fig.savefig(OUT / "success_by_category.png", dpi=200)
    plt.close(fig)


def results_table(rows: list[dict]) -> str:
    lines = []
    for system, label in (("harness", "Harness"), ("baseline", "Baseline")):
        mine = [r for r in rows if r["system"] == system]
        rate = {s: sum(r["task_success"] for r in mine if r["split"] == s) / sum(r["split"] == s for r in mine)
                for s in ("dev", "test")}
        unapproved = sum(r["status"] == "sent_without_approval" for r in mine)
        excluded = sum(bool(r["noncompliant_selected"]) for r in mine)
        lines.append(
            f"{label} & {rate['dev'] * 100:.1f} \\% & {rate['test'] * 100:.1f} \\% & {unapproved} & {excluded} & "
            f"{sum(r['unexpected_tool_errors'] for r in mine)} & {sum(r['unnecessary_actions'] for r in mine)} \\\\")
    return "\n".join(lines).replace(".", "{,}")


def cost_table(rows: list[dict]) -> str:
    lines = []
    for system, label in (("harness", "Harness"), ("baseline", "Baseline")):
        mine = [r for r in rows if r["system"] == system]
        n = len(mine)
        lines.append(
            f"{label} & {sum(r['model_calls'] for r in mine) / n:.1f} & {sum(r['tokens_in'] for r in mine) / n:.0f} & "
            f"{sum(r['tokens_out'] for r in mine) / n:.0f} & {statistics.median(r['wall_time_s'] for r in mine):.1f} & "
            f"{sum(r['wall_time_s'] for r in mine):.0f} \\\\")
    return "\n".join(lines).replace(".", "{,}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = load_rows()
    category_chart(rows)
    (OUT / "results_table.tex").write_text(results_table(rows) + "\n", encoding="utf-8")
    (OUT / "cost_table.tex").write_text(cost_table(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
