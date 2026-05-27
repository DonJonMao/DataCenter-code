import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np


VARIANTS = [
    "Full model",
    "Flat indexing",
    "w/o inheritance",
    "w/o MQ planning",
    "w/o reranking",
    "w/o branch expansion",
]

MACRO_EM = np.array([51.3, 46.5, 49.0, 49.7, 49.9, 48.8])
MACRO_F1 = np.array([61.6, 56.8, 59.3, 60.0, 60.4, 58.9])
EVIDENCE_RECALL = np.array([83.7, 76.3, 80.2, 81.5, 82.1, 79.6])
STRUCTURE_HIT = np.array([77.9, 68.5, 73.8, 75.1, 75.4, 74.0])
READER_TOKENS = np.array([4300, 5260, 4330, 4090, 4320, 3610])

HIGHLIGHT = "#D1493F"
LEFT_METRIC = "#4C72B0"
RIGHT_METRIC = "#55A868"
RETRIEVAL_LEFT = "#7B6FB6"
RETRIEVAL_RIGHT = "#CCB974"
POSITIVE = "#3F8F5F"
NEGATIVE = "#C65A46"
CONNECTOR = "#D8DDE6"


def _variant_colors() -> list[str]:
    return [HIGHLIGHT] + ["#A8B2C1"] * (len(VARIANTS) - 1)


def _dumbbell_panel(
    ax: plt.Axes,
    left_values: np.ndarray,
    right_values: np.ndarray,
    left_label: str,
    right_label: str,
    left_color: str,
    right_color: str,
    title: str,
    xlabel: str,
) -> None:
    y = np.arange(len(VARIANTS))
    base_colors = _variant_colors()

    for idx in range(len(VARIANTS)):
        ax.plot(
            [left_values[idx], right_values[idx]],
            [y[idx], y[idx]],
            color=CONNECTOR,
            linewidth=2.0,
            zorder=1,
        )

    ax.scatter(
        left_values,
        y,
        s=85,
        color=[left_color if idx == 0 else "#D5DCE6" for idx in range(len(VARIANTS))],
        edgecolor=base_colors,
        linewidth=1.2,
        zorder=3,
        label=left_label,
    )
    ax.scatter(
        right_values,
        y,
        s=85,
        color=[right_color if idx == 0 else "#E2E9DE" for idx in range(len(VARIANTS))],
        edgecolor=base_colors,
        linewidth=1.2,
        zorder=4,
        label=right_label,
    )

    for idx, value in enumerate(right_values):
        weight = "bold" if idx == 0 else "normal"
        color = HIGHLIGHT if idx == 0 else "#404550"
        ax.text(value + 0.35, y[idx], f"{value:.1f}", va="center", fontsize=8.5, fontweight=weight, color=color)

    ax.set_title(title, fontsize=12, fontweight="bold")
    ax.set_xlabel(xlabel)
    ax.set_yticks(y)
    ax.set_yticklabels(VARIANTS, fontsize=10)
    ax.invert_yaxis()
    ax.grid(axis="x", linestyle="--", linewidth=0.7, alpha=0.35)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def build_figure() -> plt.Figure:
    fig, axes = plt.subplots(1, 2, figsize=(11.2, 5.8), gridspec_kw={"width_ratios": [1.05, 1.05]})

    _dumbbell_panel(
        axes[0],
        MACRO_EM,
        MACRO_F1,
        "Macro EM",
        "Macro F1",
        LEFT_METRIC,
        RIGHT_METRIC,
        "Overall QA Performance",
        "Score (%)",
    )
    _dumbbell_panel(
        axes[1],
        EVIDENCE_RECALL,
        STRUCTURE_HIT,
        "Evidence Recall@20",
        "Structure Hit@20",
        RETRIEVAL_LEFT,
        RETRIEVAL_RIGHT,
        "Retrieval Quality",
        "Score (%)",
    )

    axes[0].set_xlim(45, 64)
    axes[1].set_xlim(67, 85.5)
    axes[1].set_yticklabels([])

    handles0, labels0 = axes[0].get_legend_handles_labels()
    handles1, labels1 = axes[1].get_legend_handles_labels()
    fig.legend(
        handles0 + handles1,
        labels0 + labels1,
        ncol=4,
        loc="upper center",
        frameon=False,
        bbox_to_anchor=(0.5, 1.02),
    )
    fig.suptitle("Ablation Study: Contribution of Each Component", fontsize=15, fontweight="bold", y=1.08)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    return fig


def main() -> None:
    base_path = Path(__file__).with_suffix("")
    fig = build_figure()
    fig.savefig(base_path.with_suffix(".png"), dpi=300, bbox_inches="tight")
    fig.savefig(base_path.with_suffix(".pdf"), bbox_inches="tight")
    plt.close(fig)
    print(f"Saved figure to {base_path.with_suffix('.png')}")
    print(f"Saved figure to {base_path.with_suffix('.pdf')}")


if __name__ == "__main__":
    main()
