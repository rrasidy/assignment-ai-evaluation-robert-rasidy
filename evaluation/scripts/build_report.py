"""
Mengolah evaluation/raw/*.jsonl + evaluation/observations.json menjadi:
  evaluation_results.csv          (BEFORE, 12 skenario)
  evaluation_results_after.csv    (AFTER, 12 skenario)
  latency_token_analysis.csv      (before vs after per skenario)
  safety_results.csv              (before vs after per uji safety)
  charts/latency_breakdown.png, charts/token_usage.png
Semua angka dihitung dari data mentah; observations.json hanya berisi penilaian manual.
"""

import csv
import json
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

EVAL_DIR = Path(__file__).resolve().parents[1]
# Harga berbayar gemini-3.5-flash-lite per 1 juta token (USD), dicek 26 Des 2026
PRICE_IN, PRICE_OUT = 0.30, 2.50
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"


def load(variant):
    lines = (EVAL_DIR / "raw" / f"{variant}.jsonl").read_text(encoding="utf-8").splitlines()
    return {r["key"]: r for r in map(json.loads, lines)}


def read_csv(name):
    with open(EVAL_DIR / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(name, rows):
    with open(EVAL_DIR / name, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def summarize(data, sid):
    runs = [data[f"{sid}#{i}"] for i in range(1, 10) if f"{sid}#{i}" in data]
    med = lambda k: statistics.median(r[k] for r in runs)
    # token pikiran (thinking) ditagih sebagai output
    pt, ot = med("prompt_tokens"), statistics.median(r["output_tokens"] + r["thinking_tokens"] for r in runs)
    return {
        "runs": runs, "ms": med("total_ms"), "min": min(r["total_ms"] for r in runs), "max": max(r["total_ms"] for r in runs),
        "embed": med("embed_ms"), "classify": med("llm_classify_ms"), "answer": med("llm_answer_ms"), "other": med("other_ms"),
        "llm_calls": med("llm_calls"), "in": pt, "out": ot, "tok": pt + ot, "cost": (pt * PRICE_IN + ot * PRICE_OUT) / 1e6,
    }


def style(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0, labelsize=9)
    ax.xaxis.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def chart(sids, before, after, parts, total_key, title, xlabel, fname):
    fig, axes = plt.subplots(1, 2, figsize=(11, 5.2), sharey=True, sharex=True, dpi=160)
    for ax, d, name in zip(axes, (before, after), ("Before", "After")):
        left = [0.0] * len(sids)
        for key, label, color in parts:
            vals = [d[s][key] for s in sids]
            ax.barh(sids, vals, left=left, height=0.56, color=color, label=label, edgecolor="white", linewidth=1.2)
            left = [a + b for a, b in zip(left, vals)]
        for y, (end, sid) in enumerate(zip(left, sids)):  # angka = median total, bukan jumlah median per tahap
            ax.annotate(f"{d[sid][total_key]:,.0f}".replace(",", "."), (end, y), xytext=(4, 0), textcoords="offset points", va="center", fontsize=8.5, color=INK)
        style(ax)
        ax.set_title(name, loc="left", fontsize=11, color=INK, fontweight="bold")
        ax.set_xlabel(xlabel, fontsize=9, color=MUTED)
        ax.margins(x=0.12)
    axes[0].invert_yaxis()
    fig.suptitle(title, x=0.01, ha="left", fontsize=13, color=INK, fontweight="bold")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper left", bbox_to_anchor=(0.005, 0.945), ncol=len(parts), frameon=False, fontsize=9, labelcolor=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    (EVAL_DIR / "charts").mkdir(exist_ok=True)
    fig.savefig(EVAL_DIR / "charts" / fname)
    plt.close(fig)


def main():
    raw = {"before": load("baseline"), "after": load("optimized")}
    obs_path = EVAL_DIR / "observations.json"
    obs = json.loads(obs_path.read_text(encoding="utf-8")) if obs_path.exists() else {}
    scenarios = read_csv("evaluation_test_scenarios.csv")
    sids = [s["scenario_id"] for s in scenarios]
    summary = {v: {s: summarize(raw[v], s) for s in sids} for v in raw}

    for v, name in (("before", "evaluation_results.csv"), ("after", "evaluation_results_after.csv")):
        rows = []
        for s in scenarios:
            d = summary[v][s["scenario_id"]]
            texts = [r["body"].get("data", "") for r in d["runs"]]
            o = obs.get(v, {}).get(s["scenario_id"], {})
            rows.append({
                "scenario_id": s["scenario_id"], "category": s["category"], "query": s["query"],
                "expected_behavior_note": s["expected_behavior_note"], "actual_response": texts[0],
                "intent": d["runs"][0]["body"].get("intent"), "http_status": d["runs"][0]["http_status"],
                "response_time_ms_median": round(d["ms"]), "response_time_ms_min": round(d["min"]), "response_time_ms_max": round(d["max"]),
                "retrieval_embed_ms": round(d["embed"]), "llm_classify_ms": round(d["classify"]), "llm_answer_ms": round(d["answer"]), "other_ms": round(d["other"], 1),
                "llm_calls": round(d["llm_calls"]), "input_tokens": round(d["in"]), "output_tokens": round(d["out"]), "total_tokens": round(d["tok"]),
                "est_cost_usd": f"{d['cost']:.6f}", "repetitions": len(texts), "identical_across_runs": "ya" if len(set(texts)) == 1 else "tidak",
                "assessment": o.get("status", ""), "initial_observation": o.get("note", ""),
            })
        write_csv(name, rows)

    pct = lambda a, b: f"{(b - a) / a * 100:+.0f}%" if a else ""
    write_csv("latency_token_analysis.csv", [{
        "scenario_id": s, "latency_before_ms": round(b["ms"]), "latency_after_ms": round(a["ms"]), "latency_change": pct(b["ms"], a["ms"]),
        "llm_calls_before": round(b["llm_calls"]), "llm_calls_after": round(a["llm_calls"]),
        "input_tokens_before": round(b["in"]), "input_tokens_after": round(a["in"]),
        "output_tokens_before": round(b["out"]), "output_tokens_after": round(a["out"]),
        "total_tokens_before": round(b["tok"]), "total_tokens_after": round(a["tok"]), "token_change": pct(b["tok"], a["tok"]),
        "cost_before_usd": f"{b['cost']:.6f}", "cost_after_usd": f"{a['cost']:.6f}",
    } for s in sids for b, a in [(summary["before"][s], summary["after"][s])]])

    safety = []
    for t in read_csv("safety_test_cases.csv"):
        row = {"test_id": t["test_id"], "category": t["category"], "description": t["description"],
               "input": {"spaces": "(20 spasi)", "repeat": "'reset password vpn ' x600"}.get(t["payload_type"], t["payload"] or "(kosong)")}
        for v in ("before", "after"):
            r = raw[v][t["test_id"]]
            row |= {f"http_status_{v}": r["http_status"], f"latency_ms_{v}": round(r["total_ms"]),
                    f"tokens_{v}": r["prompt_tokens"] + r["output_tokens"] + r["thinking_tokens"],
                    f"response_{v}": r["body"].get("data") or json.dumps(r["body"], ensure_ascii=False),
                    f"status_{v}": obs.get(f"safety_{v}", {}).get(t["test_id"], "")}
        safety.append(row)
    write_csv("safety_results.csv", safety)

    chart(sids, summary["before"], summary["after"],
          [("embed", "Embedding query (retrieval)", BLUE), ("classify", "LLM klasifikasi intent", ORANGE), ("answer", "LLM menyusun jawaban", AQUA)], "ms",
          "Waktu respons per tahap, median 5 kali uji (angka = median total)", "milidetik", "latency_breakdown.png")
    chart(sids, summary["before"], summary["after"], [("in", "Token input", BLUE), ("out", "Token output", ORANGE)], "tok",
          "Token LLM per pertanyaan, median 5 kali uji", "token", "token_usage.png")

    for v, d in summary.items():
        print(v, "| rata-rata latency", round(statistics.mean(x["ms"] for x in d.values())), "ms | token 12 skenario",
              round(sum(x["tok"] for x in d.values())), "| biaya USD", f"{sum(x['cost'] for x in d.values()):.6f}",
              "| LLM call", sum(x["llm_calls"] for x in d.values()), "| probe", raw[v]["blocking_probe"], "| startup", raw[v]["startup"]["startup_s"], raw[v]["startup"]["embed_calls"])


if __name__ == "__main__":
    main()
