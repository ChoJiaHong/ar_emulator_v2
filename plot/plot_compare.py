"""
Plan B: Multi-solver comparison figure.

Usage:
    python3 plot_compare.py ga:exp_ga.csv ems:exp_ems.csv lsr:exp_lsr.csv [output.pdf]

Each argument is  label:csvfile  (colon-separated).
The last argument can be an output filename ending in .pdf/.png (optional).
"""
import sys
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from pathlib import Path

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

# ── 解析命令列 ───────────────────────────────────────────────────────────────
args = sys.argv[1:]
out = "compare_solvers.pdf"
if args and (args[-1].endswith(".pdf") or args[-1].endswith(".png")):
    out = args.pop()

if not args:
    print("Usage: python3 plot_compare.py label1:file1.csv label2:file2.csv ... [out.pdf]")
    sys.exit(1)

datasets = {}
for a in args:
    label, path = a.split(":", 1)
    datasets[label] = pd.read_csv(path)

# colorblind-friendly 色盤（最多支援 6 條線）
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9"]
MARKERS = ["o", "s", "^", "D", "v", "P"]

# ── 共用函式 ────────────────────────────────────────────────────────────────
def smooth(series, window=5):
    return series.rolling(window, center=True, min_periods=1).mean()

def sat_by_users(df, bins=None):
    """
    回傳每個 n_users 值的平均 sat_rate（排除冷啟動初期 elapsed < 20s）。
    """
    df = df[df["elapsed_s"] >= 20].copy()
    return df.groupby("n_users")["sat_rate"].mean()


# ── 事件輔助函式 ─────────────────────────────────────────────────────────────

def _get_events(df):
    """回傳 [(elapsed_s, label), ...] 排序後清單。
    涵蓋：pod scale-up (pods_added > 0) 與使用者人數變化 (n_users 欄位)。"""
    events = []
    if "pods_added" in df.columns:
        for _, row in df[df["pods_added"] > 0].iterrows():
            events.append((float(row["elapsed_s"]), f"pod +{int(row['pods_added'])}"))
    if "n_users" in df.columns:
        n_arr = df["n_users"].to_numpy(dtype=int)
        t_arr = df["elapsed_s"].to_numpy(dtype=float)
        for i in range(1, len(n_arr)):
            delta = n_arr[i] - n_arr[i - 1]
            if delta != 0:
                sign = "+" if delta > 0 else ""
                events.append((float(t_arr[i]), f"usr {sign}{delta}"))
    return sorted(set(events), key=lambda x: x[0])


def _label_events_on_xaxis(ax, events, color, y_offset=0.0):
    """在橫軸下方標示事件類型（旋轉45°文字）。
    x 為資料座標，y 為 axes 比例（0=底端），clip_on=False 讓文字延伸到框外。
    y_offset：向下偏移量（axes 比例），用來錯開不同 solver 的標籤。"""
    y_base = -y_offset
    for t_evt, label in events:
        ax.text(
            t_evt, y_base, f" {label}",
            ha="left", va="top", fontsize=7, color=color, rotation=45,
            transform=ax.get_xaxis_transform(), clip_on=False,
        )


fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))

# ── (a) sat_rate vs n_users ─────────────────────────────────────────────────
ax = axes[0]
for i, (label, df) in enumerate(datasets.items()):
    sr = sat_by_users(df)
    ax.plot(sr.index, sr.values,
            color=PALETTE[i], marker=MARKERS[i], markersize=4,
            markevery=max(1, len(sr)//10),
            label=label)
ax.set_xlabel("Number of Users ($n$)")
ax.set_ylabel("Satisfaction Rate")
ax.set_title("(a) Satisfaction Rate vs. # Users")
ax.set_ylim(-0.02, 1.05)
ax.axhline(1.0, color="gray", linewidth=0.7, linestyle="--", alpha=0.5)
ax.legend()
ax.grid(True, alpha=0.25)

# ── (b) N_sat 時序（smoothed）──────────────────────────────────────────────
ax = axes[1]
for i, (label, df) in enumerate(datasets.items()):
    ax.plot(df["elapsed_s"], smooth(df["nsats"]),
            color=PALETTE[i], label=label)
ax.set_xlabel("Elapsed Time (s)")
ax.set_ylabel("$N_{sat}$ (smoothed)")
ax.set_title("(b) Satisfied Users Over Time")
ax.legend()
ax.grid(True, alpha=0.25)

# ── (c) 平均延遲時序（pose，smoothed，截斷 2000ms）────────────────────────
ax = axes[2]
LAT_CAP = 2000
for i, (label, df) in enumerate(datasets.items()):
    lat = smooth(df["avg_pose_latency_ms"].clip(upper=LAT_CAP))
    ax.plot(df["elapsed_s"], lat, color=PALETTE[i], label=label)
ax.axhline(200, color="gray", linewidth=0.8, linestyle="--", alpha=0.6)
ax.text(5, 210, "200 ms", fontsize=8, color="gray")
ax.set_xlabel("Elapsed Time (s)")
ax.set_ylabel("Avg Pose Latency (ms, clipped at 2000)")
ax.set_title("(c) Inference Latency (pose)")
ax.set_ylim(bottom=0)
ax.legend()
ax.grid(True, alpha=0.25)

Path(out).parent.mkdir(parents=True, exist_ok=True)
plt.tight_layout()
plt.savefig(out, bbox_inches="tight")
print(f"Saved: {out}")

# ── 摘要表格 ────────────────────────────────────────────────────────────────
print("\n=== Summary (steady-state, elapsed >= 20s) ===")
rows = []
for label, df in datasets.items():
    s = df[df["elapsed_s"] >= 20]
    rows.append({
        "Solver": label,
        "mean sat_rate": f"{s['sat_rate'].mean():.3f}",
        "mean N_sat": f"{s['nsats'].mean():.2f}",
        "mean pose lat (ms)": f"{s['avg_pose_latency_ms'].mean():.1f}",
        "max pods": int(s['total_pods'].max()),
        "pod changes": int(s['cumulative_pod_changes'].max()),
    })
print(pd.DataFrame(rows).to_string(index=False))

# ── 新增圖表 (d)(e): N_sat + Q score 時序比較（含橫軸事件標籤）──────────────
_p   = Path(out)
out2 = str(_p.parent / (_p.stem + "_nsat_q" + _p.suffix))

LINE_STYLES = ["-", "--", "-.", ":", "-", "--"]

fig2, (ax_nsat, ax_q) = plt.subplots(
    2, 1, figsize=(13, 9), sharex=True,
    layout="constrained",
    gridspec_kw={"height_ratios": [1, 1]},
)

for i, (label, df) in enumerate(datasets.items()):
    color  = PALETTE[i % len(PALETTE)]
    style  = LINE_STYLES[i % len(LINE_STYLES)]
    t      = df["elapsed_s"]
    events = _get_events(df)

    # (d) N_sat 比較
    ax_nsat.plot(
        t, df["nsats"],
        color=color, linestyle=style, linewidth=2.2,
        drawstyle="steps-post", label=label,
    )

    # (e) Q score 比較
    if "q_score" in df.columns:
        ax_q.plot(
            t, df["q_score"],
            color=color, linestyle=style, linewidth=2.2,
            drawstyle="steps-post", label=label,
        )
    else:
        ax_q.text(
            0.5, 0.5 - i * 0.12,
            f"[{label}]  q_score 欄位不存在",
            ha="center", va="center",
            transform=ax_q.transAxes, color=color, fontsize=9,
        )

    # 垂直事件線（兩個 panel 都畫）
    for ax in (ax_nsat, ax_q):
        for t_evt, _ in events:
            ax.axvline(t_evt, color=color, linewidth=1.0,
                       linestyle=":", alpha=0.40, zorder=1)

    # 橫軸事件文字標籤（僅底部 panel，依序垂直錯開避免重疊）
    _label_events_on_xaxis(ax_q, events, color=color, y_offset=i * 0.13)

ax_nsat.set_ylabel("$N_{sat}$  (satisfied users)")
ax_nsat.set_title("(d)  Satisfied Users ($N_{sat}$) — Multi-Solver Comparison")
ax_nsat.legend(loc="upper left", framealpha=0.85)
ax_nsat.grid(True, alpha=0.25)
ax_nsat.set_ylim(bottom=0)

ax_q.set_ylabel("$q$  (solver objective)")
ax_q.set_title("(e)  Solver Objective ($q$) — Multi-Solver Comparison")
ax_q.legend(loc="upper left", framealpha=0.85)
ax_q.grid(True, alpha=0.25)
ax_q.set_ylim(bottom=0)

for ax in (ax_nsat, ax_q):
    ax.tick_params(axis="x", labelbottom=True, labelsize=9)
    ax.set_xlabel("Elapsed Time (s)", fontsize=9)

Path(out2).parent.mkdir(parents=True, exist_ok=True)
plt.savefig(out2, bbox_inches="tight")
print(f"Saved: {out2}")
