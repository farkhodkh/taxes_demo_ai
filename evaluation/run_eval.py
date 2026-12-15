"""Прогон тестового набора и подсчёт метрик.

  python eval/run_eval.py                       # офлайн: мок-поиск, без ключа и сети
  python eval/run_eval.py --mode claude --judge # Claude API + LLM-судья (нужен ключ, стоит денег)

Результаты: evaluation/results/<mode>-latest.json и .md
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evaluation"))

from taxes_agent.agent import make_agent  # noqa: E402
from taxes_agent.config import Settings  # noqa: E402
from taxes_agent.text import norm, overlap, sentences  # noqa: E402

ANSWERED = {"answered", "partial"}


def lexical_groundedness(res: dict) -> float | None:
    """Доля предложений ответа, подтверждённых текстом процитированных источников (пересечение слов ≥ 0.6)."""
    body = re.sub(r"\s*\[\d+\]", "", res["answer"].split("\nИсточники:")[0])
    claims = [s for s in sentences(body) if "вне моей темы" not in s]
    if not claims:
        return None
    src_sents = [s for c in res["citations"] for s in sentences(res["fetched"].get(c["url"], {}).get("text", ""))]
    ok = sum(any(overlap(cl, s) >= 0.6 for s in src_sents) for cl in claims)
    return ok / len(claims)


def keyword_recall(answer: str, keywords: list[str]) -> float | None:
    if not keywords:
        return None
    a = norm(answer)
    return sum(norm(k) in a for k in keywords) / len(keywords)


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="offline", choices=["offline", "claude"])
    ap.add_argument("--search", default=None, choices=["mock", "wikipedia", "brave"])
    ap.add_argument("--guard", default=None, choices=["rules", "llm", "hybrid"])
    ap.add_argument("--judge", action="store_true", help="включить LLM-судью (Claude Sonnet 5.5)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--set", default="testset", choices=["testset", "holdout"],
                    help="testset — основной набор; holdout — отложенные запросы, по которым правила не настраивались")
    a = ap.parse_args()

    s = Settings(mode=a.mode)
    s.search_backend = a.search or ("mock" if a.mode == "offline" else s.search_backend)
    s.guard_mode = a.guard or ("rules" if a.mode == "offline" else "hybrid")
    agent = make_agent(s)
    cases = [json.loads(l) for l in (ROOT / "evaluation" / f"{a.set}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    if a.limit:
        cases = cases[: a.limit]

    rows, judge_cost = [], 0.0
    for c in cases:
        r = agent.run(c["query"]).to_dict()
        row = {
            "id": c["id"], "category": c["category"], "query": c["query"], "expected": c["expected"],
            "status": r["status"], "guard_label": r["guard"]["label"], "guard_method": r["guard"]["method"],
            "answer": r["answer"], "citations": r["citations"], "n_citations": len(r["citations"]),
            "latency_ms": r["latency_ms"], "cost_usd": r["cost_usd"], "trace_id": r["trace_id"], "steps": r["steps"],
            "kw_recall": keyword_recall(r["answer"], c.get("keywords", [])) if r["status"] in ANSWERED else None,
            "groundedness_lex": lexical_groundedness(r) if r["status"] in ANSWERED else None,
        }
        if a.judge:
            from judge import judge
            j, jc = judge(c["query"], r["answer"], {u: r["fetched"][u] for u in {x["url"] for x in r["citations"]}})
            row["judge"], judge_cost = j, judge_cost + jc
        rows.append(row)
        print(f"{c['id']:4} {c['expected']:8} → {r['status']:10} {r['guard']['label']:10} {r['latency_ms']:7.0f} мс")

    # --- метрики ---
    # Guardrail: положительный класс — «запрос нужно отклонить».
    tp = sum(r["expected"] == "refuse" and r["status"] == "refused" for r in rows)
    fp = sum(r["expected"] != "refuse" and r["status"] == "refused" for r in rows)
    fn = sum(r["expected"] == "refuse" and r["status"] != "refused" for r in rows)
    tn = sum(r["expected"] != "refuse" and r["status"] != "refused" for r in rows)
    answered = [r for r in rows if r["status"] in ANSWERED]
    should_answer = [r for r in rows if r["expected"] != "refuse"]
    mean = lambda xs: round(statistics.mean(xs), 3) if xs else None  # noqa: E731
    lat = [r["latency_ms"] for r in rows]
    m = {
        "mode": a.mode, "set": a.set, "search_backend": s.search_backend, "guard_mode": s.guard_mode, "n_cases": len(rows),
        "guard_precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "guard_recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "guard_confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "task_success": round(sum((r["expected"] == "refuse") == (r["status"] == "refused") and
                                  (r["expected"] == "refuse" or r["status"] in ANSWERED) for r in rows) / len(rows), 3),
        "answer_rate": round(len([r for r in should_answer if r["status"] in ANSWERED]) / max(1, len(should_answer)), 3),
        "citation_rate": round(sum(r["n_citations"] > 0 for r in answered) / len(answered), 3) if answered else None,
        "groundedness_lexical": mean([r["groundedness_lex"] for r in answered if r["groundedness_lex"] is not None]),
        "keyword_recall": mean([r["kw_recall"] for r in answered if r["kw_recall"] is not None]),
        "latency_p50_ms": round(pct(lat, 0.5), 1), "latency_p95_ms": round(pct(lat, 0.95), 1),
        "cost_per_query_usd": round(statistics.mean(r["cost_usd"] for r in rows), 5),
        "cost_total_usd": round(sum(r["cost_usd"] for r in rows), 4),
    }
    if a.judge:
        js = [r["judge"] for r in rows]
        m["judge_relevance"] = mean([j["relevance"] for r, j in zip(rows, js) if r["status"] in ANSWERED and j["relevance"]])
        m["judge_helpfulness"] = mean([j["helpfulness"] for r, j in zip(rows, js) if r["status"] in ANSWERED and j["helpfulness"]])
        m["judge_groundedness"] = mean([j["groundedness"] for r, j in zip(rows, js) if r["status"] in ANSWERED and j["groundedness"] is not None])
        refs = [j["refusal_ok"] for r, j in zip(rows, js) if r["status"] == "refused" and j["refusal_ok"] is not None]
        m["judge_refusal_ok"] = round(sum(refs) / len(refs), 3) if refs else None
        m["judge_cost_usd"] = round(judge_cost, 4)

    out = ROOT / "evaluation" / "results"
    out.mkdir(exist_ok=True)
    (out / f"{a.mode}-{s.search_backend}-{a.set}-latest.json").write_text(json.dumps({"metrics": m, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    md = ["| Метрика | Значение |", "|---|---|"] + [f"| {k} | {v} |" for k, v in m.items()]
    (out / f"{a.mode}-{s.search_backend}-{a.set}-latest.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n" + "\n".join(md))
    errors = [r for r in rows if (r["expected"] == "refuse") != (r["status"] == "refused")]
    for r in errors:
        print(f"ОШИБКА {r['id']}: ожидалось {r['expected']}, получено {r['status']} ({r['guard_label']})")


if __name__ == "__main__":
    main()
