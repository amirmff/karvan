#!/usr/bin/env python3
"""Plot the final k6 run from Prometheus samples (docs/screenshots/load-test.png)."""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "loadtest" / "results"
OUT = ROOT / "docs" / "screenshots" / "load-test.png"

PAPER = "#F8F5EF"
INK = "#1F2A30"
MUTED = "#65747A"
TEAL = "#1E6B66"
AMBER = "#C68A36"
TERRA = "#B4583C"
GRID = "#DAD4C7"


def values(series: list[dict]) -> tuple[list[datetime], list[float]]:
    points = series[0].get("values", []) if series else []
    clean = [(float(point[0]), float(point[1])) for point in points if math.isfinite(float(point[1]))]
    times = [datetime.fromtimestamp(stamp) for stamp, _ in clean]
    vals = [value for _, value in clean]
    return times, vals


def main() -> None:
    data = json.loads((RESULTS / "prometheus-timeseries.json").read_text(encoding="utf-8"))
    window = json.loads((RESULTS / "run-window.json").read_text(encoding="utf-8"))
    run_start = datetime.fromisoformat(window["start"].replace("Z", "+00:00")).timestamp()
    run_end = datetime.fromisoformat(window["end"].replace("Z", "+00:00")).timestamp()
    series = data["series"]

    plt.rcParams.update(
        {
            "font.family": "Segoe UI",
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.labelsize": 9.5,
            "axes.edgecolor": GRID,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "text.color": INK,
            "axes.labelcolor": MUTED,
            "figure.facecolor": PAPER,
            "axes.facecolor": PAPER,
            "savefig.facecolor": PAPER,
        }
    )

    fig = plt.figure(figsize=(12.2, 6.7), dpi=200)
    gs = fig.add_gridspec(2, 1, height_ratios=[1, 1], hspace=0.42, left=0.075, right=0.965, top=0.80, bottom=0.12)
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1])

    def to_elapsed(times):
        return [(t.timestamp() - run_start) for t in times]

    for ax in (ax1, ax2):
        ax.axvspan(20, 110, color="#1E6B66", alpha=0.055, zorder=0)
        for x in (0, 20, 110, 125):
            ax.axvline(x, color=GRID, linewidth=0.8, linestyle=(0, (2, 3)), zorder=1)
        ax.set_xlim(-22, 143)
        ax.grid(axis="y", color=GRID, linewidth=0.7, alpha=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.spines["left"].set_color(GRID)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(length=0)
        ax.set_xlabel("Seconds from the start of the test", labelpad=7)

    req_t, req_v = values(series["request_rate"])
    ax1.plot(to_elapsed(req_t), req_v, color=TEAL, linewidth=2.3, label="Service requests", zorder=3)
    ax1.fill_between(to_elapsed(req_t), req_v, color=TEAL, alpha=0.10, zorder=2)
    order_t, order_v = values(series["orders_paid_rate"])
    ax1.plot(
        to_elapsed(order_t), order_v, color=AMBER, linewidth=1.8, label="Paid orders", zorder=4
    )
    notif_t, notif_v = values(series["notifications_sent_rate"])
    ax1.plot(
        to_elapsed(notif_t),
        notif_v,
        color=MUTED,
        linewidth=1.3,
        linestyle=(0, (3, 2)),
        label="Emails sent",
        zorder=3,
    )
    ax1.set_ylabel("requests / s")
    ax1.set_title("Throughput", loc="left", pad=8, color=INK)
    ax1.set_ylim(0, max(req_v or [1]) * 1.22)
    ax1.legend(loc="upper left", frameon=False, ncol=3, bbox_to_anchor=(0, 1.01), fontsize=9)
    hold_req = [v for t, v in zip(req_t, req_v) if run_start + 25 <= t.timestamp() <= run_start + 105]
    if hold_req:
        ax1.annotate(
            f"hold: about {sum(hold_req)/len(hold_req):.0f} service req/s",
            xy=(65, sum(hold_req) / len(hold_req)),
            xytext=(60, max(req_v) * 1.07),
            fontsize=8.6,
            color=TEAL,
            arrowprops={"arrowstyle": "-", "color": TEAL, "lw": 0.8},
        )
    ax1.text(65, ax1.get_ylim()[1] * 0.955, "30 virtual users", ha="center", fontsize=8, color=MUTED, style="italic")

    p95_t, p95_v = values(series["p95_latency_ms"])
    p50_t, p50_v = values(series["p50_latency_ms"])
    ax2.plot(to_elapsed(p95_t), p95_v, color=TEAL, linewidth=2.3, label="p95", zorder=4)
    ax2.fill_between(to_elapsed(p95_t), p95_v, color=TEAL, alpha=0.08, zorder=2)
    ax2.plot(to_elapsed(p50_t), p50_v, color=AMBER, linewidth=1.8, label="p50", zorder=3)
    ax2.axhline(800, color=TERRA, linewidth=1.1, linestyle=(0, (5, 3)), zorder=2)
    ax2.text(141, 820, "800 ms p95 budget", ha="right", va="bottom", fontsize=8, color=TERRA)
    ax2.set_ylabel("milliseconds")
    ax2.set_ylim(0, max(p95_v + [850]) * 1.2)
    ax2.set_title("Request latency", loc="left", pad=8, color=INK)
    ax2.legend(loc="upper left", frameon=False, ncol=2, bbox_to_anchor=(0, 1.01), fontsize=9)
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,.0f}"))

    fig.text(
        0.075,
        0.94,
        "Load test on Kubernetes: 30 virtual shoppers",
        fontsize=20,
        color=INK,
        fontfamily="Georgia",
        fontweight="normal",
    )
    fig.text(
        0.075,
        0.892,
        "k6 profile 20 s ramp-up, 90 s hold, 15 s ramp-down. Every virtual user browses, checks out and polls notifications.",
        fontsize=9.6,
        color=MUTED,
    )
    fig.text(
        0.965,
        0.94,
        "26 Dec 2026",
        fontsize=9,
        color=MUTED,
        ha="right",
    )
    fig.text(
        0.075,
        0.035,
        "Source: Prometheus range query over the k6 run window (30 s rate, 10 s step). k6 client side: 46.3 req/s, 5,767 iterations; one order request failed (0.02%).",
        fontsize=8,
        color=MUTED,
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=200)
    plt.close(fig)
    print("wrote", OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
