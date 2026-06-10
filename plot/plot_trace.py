"""
Plan A: Thesis-quality 4-panel scenario trace figure.

Panels:
  (a) n_users / N_sat / sat_rate
  (b) Effective FPS per service
  (c) Avg latency per service
  (d) Service deployment per node (Gantt-style, requires node_topology column)
python3 plot_trace.py /home/hiro/git_repo/ha/Controller_v2/results/ga/s1_20260527_192440.csv
Usage:
    python3 plot_trace.py experiment_ctrl_s2_20260513_214007.csv [output.pdf]
"""
import sys
import json
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
from pathlib import Path

# ── 論文字型設定 ────────────────────────────────────────────────────────────
plt.rcParams.update({
    "font.size": 11,
    "axes.titlesize": 12,
    "axes.labelsize": 11,
    "xtick.labelsize": 10,
    "ytick.labelsize": 10,
    "legend.fontsize": 10,
    "figure.dpi": 150,
    "lines.linewidth": 1.8,
})

CSV = sys.argv[1] if len(sys.argv) > 1 else \
    "experiment_ctrl_s2_20260513_214007.csv"
OUT = sys.argv[2] if len(sys.argv) > 2 else Path(CSV).stem + "_trace.pdf"

df = pd.read_csv(CSV)
t = df["elapsed_s"]

# ── 從 per_user_detail 重算 nsats（使用本檔案定義的 FL 門檻，與 nsats 欄來源無關）──

def _recompute_nsats(row):
    """Recompute nsats from measured eff_fps using FL thresholds defined in this script."""
    try:
        detail = json.loads(row["per_user_detail"]) if isinstance(row["per_user_detail"], str) else {}
    except Exception:
        return int(row.get("nsats", 0))
    thresholds = {"pose": FL_POSE, "gesture": FL_GESTURE, "object": FL_OBJECT}
    count = 0
    for uid, info in detail.items():
        svcs = info.get("services", [])
        eff  = info.get("eff_fps", {})
        if svcs and all(eff.get(s, 0) >= thresholds.get(s, 0) for s in svcs):
            count += 1
    return count

# ── 色盤（colorblind-friendly）─────────────────────────────────────────────
C_POSE    = "#0072B2"   # blue
C_GESTURE = "#E69F00"   # orange
C_OBJECT  = "#009E73"   # green
C_USERS   = "#999999"   # grey fill
C_NSAT    = "#D55E00"   # vermillion
C_SAT     = "#56B4E9"   # sky blue

# QoS 門檻（來自 serviceSpec_mul.json）
FL_POSE    = 10   # f_l
FH_POSE    = 20   # f_h
FL_GESTURE = 10
FH_GESTURE = 20
FL_OBJECT  = 3
FH_OBJECT  = 6

# 用 FL 門檻從 per_user_detail 重算 nsats / sat_rate，覆蓋 CSV 欄位
if "per_user_detail" in df.columns:
    df["nsats"]    = df.apply(_recompute_nsats, axis=1)
    df["sat_rate"] = df.apply(
        lambda r: r["nsats"] / r["n_users"] if r["n_users"] > 0 else 0.0, axis=1)

fig, axes = plt.subplots(7, 1, figsize=(10, 21), sharex=True,
                         layout="constrained",
                         gridspec_kw={"hspace": 0.08, "height_ratios": [2, 1.5, 1.5, 1.5, 1.8, 1.5, 1.5]})

# ── Panel 1: n_users vs N_sat + sat_rate ──────────────────────────────────
ax1 = axes[0]
ax1r = ax1.twinx()

ax1.plot(t, df["n_users"], color=C_USERS, linewidth=1.5, drawstyle="steps-post", label="# Users (total)")
ax1.plot(t, df["nsats"], color=C_NSAT, linewidth=2.2, drawstyle="steps-post", label="$N_{sat}$")
ax1r.plot(t, df["sat_rate"], color=C_SAT, linewidth=1.5, drawstyle="steps-post", label="Sat. Rate")
ax1r.axhline(1.0, color="black", linewidth=0.7, linestyle="--", alpha=0.4)
ax1r.set_ylim(-0.05, 1.15)
ax1r.set_ylabel("Satisfaction Rate", color=C_SAT)
ax1r.tick_params(axis="y", labelcolor=C_SAT)

ax1.set_ylabel("User Count")
ax1.set_title("(a) Users and QoS Satisfaction Over Time")

h1, l1 = ax1.get_legend_handles_labels()
h2, l2 = ax1r.get_legend_handles_labels()
ax1.legend(h1 + h2, l1 + l2, loc="upper left", framealpha=0.85)
ax1.grid(True, alpha=0.25)

# ── Panel 2: Effective FPS per service ────────────────────────────────────
ax2 = axes[1]

ax2.plot(t, df["eff_pose_fps"],    color=C_POSE,    label="pose (eff)")
ax2.plot(t, df["eff_gesture_fps"], color=C_GESTURE, label="gesture (eff)")
ax2.plot(t, df["eff_object_fps"],  color=C_OBJECT,  label="object (eff)")

# f_l 參考線
ax2.axhline(FL_POSE,    color=C_POSE,    linewidth=0.9, linestyle="--", alpha=0.5)
ax2.axhline(FL_GESTURE, color=C_GESTURE, linewidth=0.9, linestyle="--", alpha=0.5)
ax2.axhline(FL_OBJECT,  color=C_OBJECT,  linewidth=0.9, linestyle="--", alpha=0.5)

# 標注 f_l 位置
ax2.text(t.max() * 1.001, FL_POSE,    f"$f^l$={FL_POSE}",    va="center",
         fontsize=8, color=C_POSE)
ax2.text(t.max() * 1.001, FL_GESTURE, f"$f^l$={FL_GESTURE}", va="center",
         fontsize=8, color=C_GESTURE)
ax2.text(t.max() * 1.001, FL_OBJECT,  f"$f^l$={FL_OBJECT}",  va="center",
         fontsize=8, color=C_OBJECT)

ax2.set_ylabel("Effective FPS (avg per user)")
ax2.set_title("(b) Effective FPS per Service (below $f^l$ = unsatisfied)")
ax2.legend(loc="upper right", framealpha=0.85)
ax2.grid(True, alpha=0.25)

# ── Panel 3: Latency per service ──────────────────────────────────────────
ax3 = axes[2]


ax3.plot(t, df["avg_pose_latency_ms"],    color=C_POSE,    linewidth=1.5, drawstyle="steps-post", label="pose latency")
ax3.plot(t, df["avg_gesture_latency_ms"], color=C_GESTURE, linewidth=1.5, drawstyle="steps-post", label="gesture latency")
ax3.plot(t, df["avg_object_latency_ms"],  color=C_OBJECT,  linewidth=1.5, drawstyle="steps-post", label="object latency")

ax3.axhline(200, color="gray", linewidth=0.9, linestyle="--", alpha=0.6)
ax3.text(2, 210, "200 ms (QoS alert threshold)", fontsize=8, color="gray")

ax3.set_ylabel("Avg Latency (ms)")
ax3.set_title("(c) Average Inference Latency per Service")
ax3.set_ylim(bottom=0)
ax3.legend(loc="upper right", framealpha=0.85)
ax3.grid(True, alpha=0.25)

# ── Panel 4: Invalid (wasted) FPS ─────────────────────────────────────────
ax4 = axes[3]

wasted_pose    = (df["real_pose_fps"]    - df["eff_pose_fps"]).clip(lower=0)
wasted_gesture = (df["real_gesture_fps"] - df["eff_gesture_fps"]).clip(lower=0)
wasted_object  = (df["real_object_fps"]  - df["eff_object_fps"]).clip(lower=0)

ax4.fill_between(t, wasted_pose,    alpha=0.35, color=C_POSE,    step="post")
ax4.fill_between(t, wasted_gesture, alpha=0.35, color=C_GESTURE, step="post")
ax4.fill_between(t, wasted_object,  alpha=0.35, color=C_OBJECT,  step="post")
ax4.plot(t, wasted_pose,    color=C_POSE,    linewidth=1.2, label="pose (wasted)")
ax4.plot(t, wasted_gesture, color=C_GESTURE, linewidth=1.2, label="gesture (wasted)")
ax4.plot(t, wasted_object,  color=C_OBJECT,  linewidth=1.2, label="object (wasted)")

ax4.set_ylabel("FPS")
ax4.set_title("(d) Invalid FPS per Service  (real − effective, latency exceeded threshold)")
ax4.legend(loc="upper right", framealpha=0.85)
ax4.grid(True, alpha=0.25)

# ── Panel 5: Node deployment Gantt ────────────────────────────────────────
ax5 = axes[4]
SVC_COLORS = {"pose": C_POSE, "gesture": C_GESTURE, "object": C_OBJECT}

if "node_topology" not in df.columns:
    ax5.text(0.5, 0.5,
             "node_topology column not in CSV\n"
             "(re-run experiment with updated experiment_ctrl.py)",
             ha="center", va="center", transform=ax5.transAxes,
             color="gray", fontsize=10)
    ax5.set_title("(e) Service Deployment per Node  [data not available]")
else:
    # Parse JSON → list of dicts
    def _parse_topo(v):
        try:
            return json.loads(v) if isinstance(v, str) else {}
        except Exception:
            return {}

    parsed = [_parse_topo(v) for v in df["node_topology"]]

    # Collect all (node, service) pairs that ever appear
    all_pairs = set()
    for d in parsed:
        for node, svcs in d.items():
            for svc in svcs:
                all_pairs.add((node, svc))

    pairs = sorted(all_pairs)          # sorted: node asc, then service asc
    n_rows = len(pairs)

    if n_rows == 0:
        ax5.text(0.5, 0.5, "no topology data recorded",
                 ha="center", va="center", transform=ax5.transAxes, color="gray")
    else:
        y_labels = [f"{node}  /  {svc}" for node, svc in pairs]

        for row_idx, (node, svc) in enumerate(pairs):
            deployed = [1 if (node in d and svc in d.get(node, {})) else 0
                        for d in parsed]
            color = SVC_COLORS.get(svc, "gray")
            ax5.fill_between(t, row_idx - 0.42, row_idx + 0.42,
                             where=deployed,
                             color=color, alpha=0.75, step="post")
            # thin background stripe for readability
            ax5.axhspan(row_idx - 0.5, row_idx + 0.5,
                        color="black", alpha=0.03)

        ax5.set_yticks(range(n_rows))
        ax5.set_yticklabels(y_labels, fontsize=9)
        ax5.set_ylim(-0.6, n_rows - 0.4)

        # Service legend
        patches = [mpatches.Patch(color=SVC_COLORS[s], label=s, alpha=0.75)
                   for s in ["pose", "gesture", "object"] if s in SVC_COLORS]
        ax5.legend(handles=patches, loc="upper right", framealpha=0.85)

    ax5.set_title("(e) Service Deployment per Node")
    ax5.grid(axis="x", alpha=0.25)

ax5.set_ylabel("Node  /  Service")
ax5.set_xlabel("Elapsed Time (s)")

# ── Panel 6: Supply vs Demand ─────────────────────────────────────────────
ax6 = axes[5]
ax6r = ax6.twinx()

C_SUPPLY = "#009E73"   # green
C_DEMAND = "#CC79A7"   # purple
C_UTIL   = "#56B4E9"   # sky blue

HAS_SUPPLY = "deployed_capacity_fps" in df.columns and "total_allocated_fps" in df.columns

if HAS_SUPPLY:
    supply = df["deployed_capacity_fps"].fillna(0)
    demand = df["total_allocated_fps"].fillna(0)
    util   = df["capacity_utilization"].fillna(0) if "capacity_utilization" in df.columns else None

    ax6.plot(t, supply, color=C_SUPPLY, linewidth=2.0, drawstyle="steps-post", label="Supply (deployed capacity)")
    ax6.plot(t, demand, color=C_DEMAND, linewidth=1.5, drawstyle="steps-post", label="Demand (allocated FPS)")
    ax6.fill_between(t, demand, supply, step="post", alpha=0.12, color=C_SUPPLY, label="Unused capacity")

    if util is not None:
        ax6r.plot(t, util, color=C_UTIL, linewidth=1.5, drawstyle="steps-post", label="Utilization")
        ax6r.axhline(1.0, color="black", linewidth=0.7, linestyle="--", alpha=0.4)
        ax6r.set_ylim(-0.05, 1.15)
        ax6r.set_ylabel("Utilization", color=C_UTIL)
        ax6r.tick_params(axis="y", labelcolor=C_UTIL)

    h1, l1 = ax6.get_legend_handles_labels()
    h2, l2 = ax6r.get_legend_handles_labels()
    ax6.legend(h1 + h2, l1 + l2, loc="upper left", framealpha=0.85)
    ax6.set_ylim(bottom=0)
else:
    ax6.text(0.5, 0.5, "deployed_capacity_fps / total_allocated_fps not in CSV",
             ha="center", va="center", transform=ax6.transAxes, color="gray", fontsize=10)

ax6.set_ylabel("FPS")
ax6.set_title("(f) Service Supply vs Demand")
ax6.grid(True, alpha=0.25)

# ── Panel 7: Q score vs N_sat ─────────────────────────────────────────────
ax7 = axes[6]
ax7r = ax7.twinx()

C_QSCORE = "#F0E442"   # yellow
C_NSAT2  = "#D55E00"   # same as C_NSAT

if "q_score" in df.columns:
    ax7.plot(t, df["q_score"], color=C_QSCORE, linewidth=2.0,
             drawstyle="steps-post", label="$q$ (solver objective)")
    ax7.set_ylabel("Q Score", color=C_QSCORE)
    ax7.tick_params(axis="y", labelcolor=C_QSCORE)
    ax7.set_ylim(bottom=0)

ax7r.plot(t, df["nsats"], color=C_NSAT2, linewidth=1.5,
          drawstyle="steps-post", label="$N_{sat}$")
ax7r.set_ylabel("$N_{sat}$", color=C_NSAT2)
ax7r.tick_params(axis="y", labelcolor=C_NSAT2)
ax7r.set_ylim(bottom=0)

h1, l1 = ax7.get_legend_handles_labels()
h2, l2 = ax7r.get_legend_handles_labels()
ax7.legend(h1 + h2, l1 + l2, loc="upper left", framealpha=0.85)
ax7.set_title("(g) Solver Objective $q$ vs $N_{sat}$")
ax7.grid(True, alpha=0.25)

# ── 事件標注（冷啟動、pod 擴充）────────────────────────────────────────────
pod_events = df[df["pods_added"] > 0][["elapsed_s", "pods_added"]]
for _, row in pod_events.iterrows():
    for ax in axes:
        ax.axvline(row["elapsed_s"], color="purple", linewidth=0.7,
                   linestyle=":", alpha=0.5)

# 冷啟動期標注（第一個 nsats>0 之前）
first_sat_t = df[df["nsats"] > 0]["elapsed_s"].iloc[0] if (df["nsats"] > 0).any() else 0
for ax in axes:
    ax.axvspan(0, first_sat_t, alpha=0.06, color="red")
axes[0].text(first_sat_t / 2, ax1.get_ylim()[1] * 0.85, "cold\nstart",
             ha="center", fontsize=8, color="red", alpha=0.7)

# ── 所有 Panel 顯示橫軸刻度 ─────────────────────────────────────────────────
for ax in axes:
    ax.tick_params(axis="x", labelbottom=True, labelsize=9)
    ax.set_xlabel("Elapsed Time (s)", fontsize=9)

Path(OUT).parent.mkdir(parents=True, exist_ok=True)
plt.savefig(OUT, bbox_inches="tight")
print(f"Saved: {OUT}")
