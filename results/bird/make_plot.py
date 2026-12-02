"""Figure for examples/bird/README.md: mean TEST gain after each AutoHelix iteration against the
optimizer's cost, the final harnesses' mean, and Claude Code /goal's mean (DEV unlocked).

    python results/bird/make_plot.py    # writes assets/bird_progress-{light,dark}.png

results.json holds every number (see its "about"); TEST was scored for every accepted harness,
intermediate ones included, after the runs.
"""

import json
import os
import statistics as st

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "..", "..", "assets")
data = json.load(open(os.path.join(HERE, "results.json")))
THEMES = {
    "light": {"surface": "#fcfcfb", "text": "#0b0b0b", "muted": "#52514e", "grid": "#e4e3df",
              "series": ["#2a78d6", "#eb6834"]},
    "dark": {"surface": "#1a1a19", "text": "#f0efec", "muted": "#c3c2b7", "grid": "#383835",
             "series": ["#3987e5", "#d95926"]},
}
ITERATIONS = (1, 2, 3)  # every run has these; run e has a 4th


def autohelix():
    runs = list(data["autohelix"].values())
    stock_dev = st.mean(r["iterations"][0]["dev_accuracy"] for r in runs)  # the five baselines
    xs, test, dev = [0.0], [0.0], [0.0]
    for i in ITERATIONS:
        xs.append(st.mean(r["iterations"][i]["cum_cost_usd"] for r in runs))
        test.append(st.mean(r["iterations"][i]["test"]["gain"] for r in runs))
        dev.append(st.mean(r["iterations"][i]["dev_accuracy"] for r in runs) - stock_dev)
    final_x = st.mean(r["total_cost_usd"] for r in runs)
    final_y = st.mean(r["iterations"][-1]["test"]["gain"] for r in runs)
    return xs, test, dev, final_x, final_y


def goal():
    sessions = data["goal_dev_unlocked"].values()
    return st.mean(s["cost_usd"] for s in sessions), st.mean(s["test"]["gain"] for s in sessions)


def draw(theme):
    t = THEMES[theme]
    blue, orange = t["series"]
    xs, test, dev, fx, fy = autohelix()
    gx, gy = goal()
    fig, ax = plt.subplots(figsize=(9, 5.2), dpi=160)
    fig.patch.set_facecolor(t["surface"])
    ax.set_facecolor(t["surface"])
    ax.plot(xs, dev, color=blue, alpha=0.45 if theme == "light" else 0.7, linewidth=1.6, linestyle="--", zorder=1,
            label="AutoHelix on DEV (the optimizer sees it after each iteration)")
    ax.plot(xs + [fx], test + [fy], color=blue, linewidth=2.6, solid_capstyle="round", zorder=2,
            label="AutoHelix on TEST: iterations 1-3, then the final harness")
    ax.plot(xs[1:], test[1:], "o", color=blue, markersize=7, markeredgecolor=t["surface"],
            markeredgewidth=2, zorder=3)
    ax.plot([fx], [fy], "o", color=blue, markersize=10, markeredgecolor=t["surface"],
            markeredgewidth=2, zorder=4)
    ax.annotate(f"+{fy:.1f}", (fx, fy), xytext=(10, 0), textcoords="offset points", va="center",
                color=t["text"], fontsize=11, fontweight="bold")
    ax.plot([gx], [gy], "D", color=orange, markersize=10, markeredgecolor=t["surface"],
            markeredgewidth=2, zorder=4, label="Claude Code /goal on TEST: one session per run")
    ax.annotate(f"+{gy:.1f}", (gx, gy), xytext=(-10, 10), textcoords="offset points", ha="right",
                va="bottom", color=t["text"], fontsize=11, fontweight="bold")
    ax.set_xlim(0, 6)
    ax.set_ylim(0, 12)
    ax.xaxis.set_major_formatter(lambda v, _: f"${v:.0f}")
    ax.set_xlabel("optimizer API cost per run (USD, mean over 5 runs)", color=t["muted"], fontsize=10)
    ax.set_ylabel("accuracy gain over the stock agent (points)", color=t["muted"], fontsize=10)
    ax.grid(True, color=t["grid"], linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(t["grid"])
    ax.tick_params(colors=t["muted"], labelsize=9)
    ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=t["text"])
    fig.suptitle("BIRD text-to-SQL: improving an agent for databases it hasn't seen",
                 x=0.07, ha="left", color=t["text"], fontsize=12.5, fontweight="bold")
    ax.set_title("Means over 5 runs each · TEST: 195 questions on 4 databases no run saw, 3 repeats, "
                 "scored after the runs\nagent: Claude Haiku 5.5 · optimizer: Claude Opus 5.5 · same goal · "
                 "/goal stopped on its own in every session", loc="left", color=t["muted"], fontsize=8.6)
    fig.tight_layout()
    path = os.path.join(ASSETS, f"bird_progress-{theme}.png")
    fig.savefig(path, facecolor=t["surface"])
    print("wrote", os.path.relpath(path))


xs, test, dev, fx, fy = autohelix()
print("AutoHelix TEST by iteration", [f"{y:+.1f}" for y in test[1:]], f"final {fy:+.1f} at ${fx:.2f}")
print("AutoHelix DEV by iteration ", [f"{y:+.1f}" for y in dev[1:]])
print("/goal TEST {1:+.1f} at ${0:.2f}".format(*goal()))
for theme in THEMES:
    draw(theme)
