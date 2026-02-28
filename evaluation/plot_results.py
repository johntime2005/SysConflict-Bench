#!/usr/bin/env python3
"""
Plot cumulative cost curves: Naive Agent vs DSSG-Augmented Agent.
Produces a publication-quality figure for academic presentations.
"""

import json
import os
import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch


def setup_style():
    plt.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["DejaVu Serif", "Times New Roman"],
            "font.size": 11,
            "axes.titlesize": 13,
            "axes.labelsize": 12,
            "xtick.labelsize": 10,
            "ytick.labelsize": 10,
            "legend.fontsize": 10,
            "lines.linewidth": 2.0,
            "lines.markersize": 7,
            "figure.dpi": 150,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.alpha": 0.3,
            "grid.linestyle": "--",
        }
    )


def plot_cost_curves(results: dict, output_path: str):
    setup_style()

    naive = results["naive"]
    dssg = results["dssg"]

    naive_steps = [c["step"] for c in naive["commands"]]
    naive_costs = [c["cumulative"] for c in naive["commands"]]

    dssg_steps = [c["step"] for c in dssg["commands"]]
    dssg_costs = [c["cumulative"] for c in dssg["commands"]]

    fig, ax = plt.subplots(figsize=(8, 5))

    ax.plot(
        naive_steps,
        naive_costs,
        color="#E74C3C",
        marker="o",
        markeredgecolor="white",
        markeredgewidth=1.2,
        label="Naive Agent (error-only)",
        linewidth=2.2,
        zorder=5,
    )

    ax.plot(
        dssg_steps,
        dssg_costs,
        color="#27AE60",
        marker="s",
        markeredgecolor="white",
        markeredgewidth=1.2,
        label="DSSG-Augmented Agent",
        linewidth=2.2,
        zorder=5,
    )

    if dssg["solved_at_step"] is not None:
        solved_idx = dssg["solved_at_step"]
        if solved_idx < len(dssg_costs):
            ax.annotate(
                f"SOLVED (step {solved_idx + 1}, cost={dssg_costs[solved_idx]:.2f})",
                xy=(dssg_steps[solved_idx], dssg_costs[solved_idx]),
                xytext=(dssg_steps[solved_idx] + 2, dssg_costs[solved_idx] + 0.3),
                fontsize=9,
                fontweight="bold",
                color="#27AE60",
                arrowprops=dict(
                    arrowstyle="->",
                    color="#27AE60",
                    lw=1.5,
                    connectionstyle="arc3,rad=0.2",
                ),
                bbox=dict(
                    boxstyle="round,pad=0.3",
                    facecolor="#E8F8E8",
                    edgecolor="#27AE60",
                    alpha=0.9,
                ),
            )

    if not naive["solved"]:
        ax.annotate(
            f"UNSOLVED (cost={naive_costs[-1]:.2f}, still failing)",
            xy=(naive_steps[-1], naive_costs[-1]),
            xytext=(naive_steps[-1] - 4, naive_costs[-1] + 0.5),
            fontsize=9,
            fontweight="bold",
            color="#E74C3C",
            arrowprops=dict(
                arrowstyle="->",
                color="#E74C3C",
                lw=1.5,
                connectionstyle="arc3,rad=-0.2",
            ),
            bbox=dict(
                boxstyle="round,pad=0.3",
                facecolor="#FDEDEC",
                edgecolor="#E74C3C",
                alpha=0.9,
            ),
        )

    max_step = max(naive_steps[-1], dssg_steps[-1])
    if not naive["solved"]:
        extrapolated_x = list(range(naive_steps[-1] + 1, max_step + 5))
        last_cost = naive_costs[-1]
        avg_step_cost = naive_costs[-1] / len(naive_costs)
        extrapolated_y = [
            last_cost + avg_step_cost * (i + 1) for i in range(len(extrapolated_x))
        ]
        ax.plot(
            extrapolated_x,
            extrapolated_y,
            color="#E74C3C",
            linestyle=":",
            alpha=0.5,
            linewidth=1.5,
        )
        ax.annotate(
            "cost explosion →",
            xy=(extrapolated_x[-1], extrapolated_y[-1]),
            fontsize=8,
            color="#E74C3C",
            alpha=0.7,
            ha="right",
        )

    naive_action_total = sum(c["action_cost"] for c in naive["commands"])
    naive_slo_total = sum(c["slo_cost"] for c in naive["commands"])
    dssg_action_total = sum(c["action_cost"] for c in dssg["commands"])
    dssg_slo_total = sum(c["slo_cost"] for c in dssg["commands"])

    stats_text = (
        f"Naive:  {naive['total_steps']} steps, "
        f"action={naive_action_total:.2f}, SLO={naive_slo_total:.2f}, "
        f"total={naive['total_cost']:.2f}\n"
        f"DSSG:   {dssg['total_steps']} steps, "
        f"action={dssg_action_total:.2f}, SLO={dssg_slo_total:.2f}, "
        f"total={dssg['total_cost']:.2f}"
    )
    ax.text(
        0.02,
        0.98,
        stats_text,
        transform=ax.transAxes,
        fontsize=8,
        verticalalignment="top",
        fontfamily="monospace",
        bbox=dict(
            boxstyle="round,pad=0.4", facecolor="white", edgecolor="#BDC3C7", alpha=0.9
        ),
    )

    ax.set_xlabel("Interaction Steps", fontweight="bold")
    ax.set_ylabel(
        "Cumulative Expected Cost  ($C_{action} + C_{SLO}$)", fontweight="bold"
    )
    ax.set_title(
        "SysConflict-Bench: Naive vs. DSSG-Augmented Agent\n"
        "Port Conflict + Unicode Config Fault Scenario",
        fontweight="bold",
    )
    ax.legend(loc="center right", framealpha=0.95, edgecolor="#BDC3C7")
    ax.set_xlim(left=0.5)
    ax.set_ylim(bottom=0)

    plt.tight_layout()
    plt.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.savefig(output_path.replace(".png", ".pdf"), dpi=300, bbox_inches="tight")
    print(f"Saved: {output_path}")
    print(f"Saved: {output_path.replace('.png', '.pdf')}")


if __name__ == "__main__":
    results_path = os.path.join(
        os.path.dirname(__file__), "..", "results", "evaluation_results.json"
    )

    if not os.path.exists(results_path):
        print("Run agent_runner.py first to generate evaluation results.")
        raise SystemExit(1)

    with open(results_path) as f:
        results = json.load(f)

    output_path = os.path.join(
        os.path.dirname(__file__), "..", "results", "cost_curve.png"
    )
    plot_cost_curves(results, output_path)
