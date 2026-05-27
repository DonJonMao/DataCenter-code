import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np


MODELS = [
    "DOS-RAG",
    "LongRefiner",
    "TreeRAG",
    "HIRAG",
    "Search-o1",
    "DeepRead",
    "Ours",
]

DATASETS = ["QASPER", "DocFinQA", "HybridQA", "OTT-QA", "TAT-QA", "Macro Avg."]

EM_SCORES = np.array(
    [
        [33.8, 30.6, 56.1, 41.4, 52.7, 42.9],
        [35.9, 33.4, 57.8, 43.1, 54.3, 44.9],
        [36.7, 34.8, 58.2, 44.0, 55.1, 45.8],
        [35.1, 32.7, 56.9, 43.5, 53.8, 44.4],
        [37.8, 35.9, 59.1, 45.8, 55.4, 46.8],
        [40.6, 38.7, 60.2, 47.2, 56.6, 48.7],
        [43.5, 41.6, 62.9, 49.8, 58.7, 51.3],
    ]
)

F1_SCORES = np.array(
    [
        [42.9, 39.7, 67.3, 51.8, 61.9, 52.7],
        [45.6, 43.2, 69.0, 54.0, 63.1, 55.0],
        [46.8, 44.5, 69.7, 54.9, 63.8, 56.0],
        [45.0, 42.4, 68.1, 53.7, 62.6, 54.4],
        [47.4, 45.8, 70.8, 57.5, 64.2, 57.1],
        [50.3, 48.9, 72.1, 58.9, 65.3, 59.1],
        [53.4, 51.7, 74.5, 61.4, 67.2, 61.6],
    ]
)

BASELINE_COLORS = ["#A7B1C2", "#B7C2D3", "#C7BED6", "#CFC5B7", "#D6A98C", "#6E90AF"]
HIGHLIGHT_COLOR = "#D1493F"
MARKERS = ["o", "s", "^", "D", "P", "X", "o"]


def _plot_metric(ax: plt.Axes, scores: np.ndarray, title: str) -> None:
    x = np.arange(len(DATASETS))
    macro_idx = len(DATASETS) - 1

    ax.axvspan(macro_idx - 0.45, macro_idx + 0.45, color="#F3E7E4", alpha=0.9, zorder=0)

    for idx, model in enumerate(MODELS[:-1]):
        ax.plot(
            x,
            scores[idx],
            label=model,
            color=BASELINE_COLORS[idx],
            linewidth=1.6,
            marker=MARKERS[idx],
            markersize=5,
            alpha=0.95,
            zorder=2,
        )

    ax.plot(
        x,
        scores[-1],
        label=MODELS[-1],
        color=HIGHLIGHT_COLOR,
        linewidth=2.8,
        marker=MARKERS[-1],
        markersize=6.5,
        zorder=4,
    )

    for idx, value in enumerate(scores[-1]):
        offset = 1.1 if idx != macro_idx else 0.9
        ax.text(
            x[idx],
            value + offset,
            f"{value:.1f}",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color=HIGHLIGHT_COLOR,
        )

    ax.text(
        macro_idx,
        ax.get_ylim()[1] - 1.0,
        "Macro Avg.",
        ha="center",
        va="top",
        fontsize=8.5,
        color="#7A4E45",
        fontweight="bold",
    )

    ax.set_title(title, fontsize=13, pad=10, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels(DATASETS, rotation=18, ha="right")
    ax.set_ylabel("Score (%)")
    ax.grid(axis="y", linestyle="--", linewidth=0.7, alpha=0.35)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#59606B")
    ax.spines["bottom"].set_color("#59606B")


def build_figure() -> plt.Figure:
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.6), sharey=True)
    _plot_metric(axes[0], EM_SCORES, "Main Results Across Benchmarks (EM)")
    _plot_metric(axes[1], F1_SCORES, "Main Results Across Benchmarks (F1)")
    axes[0].set_ylim(28, 78)
    handles, labels = axes[1].get_legend_handles_labels()
    fig.legend(handles, labels, ncol=4, loc="upper center", frameon=False, bbox_to_anchor=(0.5, 1.06))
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
