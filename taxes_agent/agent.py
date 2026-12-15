"""Цикл агента. Два движка с одинаковыми инструментами и одинаковым результатом:

  OfflineAgent — детерминированный конвейер без LLM и без сети (замоканный поиск, извлекающий ответ).
                 Нужен, чтобы демо и метрики запускались где угодно.
  ClaudeAgent  — модель сама решает, что искать и читать (ручной цикл tool use на Claude API).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from .config import AGENT_MODEL, Settings, load_prompt
from .text import overlap, sentences, tokens
from .tools import answer as ans
from .tools.fetch import fetch_page
from .tools.guardrail import classify_topic
from .tools.schemas import MODEL_TOOLS, for_api
from .tools.search import web_search
from .tools.sources import rank_sources
from .tracing import Tracer

@dataclass
class AgentResult:
    query: str
    status: str                      # answered | partial | refused | no_sources | failed
    answer: str
    guard: dict
    citations: list = field(default_factory=list)
    sources: list = field(default_factory=list)       # ранжированные результаты поиска
    fetched: dict = field(default_factory=dict)       # url → текст страницы (для оценки groundedness)
    validation: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    tokens: dict = field(default_factory=dict)
    trace_id: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

class _Base:
    def __init__(self, settings: Settings | None = None, trace: bool = True):
        self.s = settings or Settings()
        self.trace = trace

    def _guard(self, query: str, tr: Tracer) -> dict:
        with tr.span("classify_topic", mode=self.s.guard_mode, scope=self.s.scope) as sp:
            g = classify_topic(query, self.s.guard_mode, self.s.scope, tr)
            sp["attrs"]["result"] = g
        return g

    def _finish(self, res: AgentResult, tr: Tracer) -> AgentResult:
        res.latency_ms, res.cost_usd, res.tokens, res.trace_id = tr.elapsed_ms, round(tr.cost, 6), dict(tr.tokens), tr.trace_id
        res.steps = [s["span"] for s in tr.spans]
        tr.spans.append({"trace_id": tr.trace_id, "span": "result", "attrs": {"status": res.status}})
        tr.flush()
        return res

    def run(self, query: str) -> AgentResult:
        tr = Tracer(self.s.trace_dir, enabled=self.trace)
        with tr.span("request", query=query):
            pass
        guard = self._guard(query, tr)
        if not guard["in_scope"]:
            return self._finish(AgentResult(query, "refused", ans.refusal_text(guard), guard), tr)
        try:
            res = self._answer(query, guard, tr)
        except Exception as e:  # noqa: BLE001 — сбой инструмента/сети не должен ронять агента
            tr.spans.append({"trace_id": tr.trace_id, "span": "error", "attrs": {"error": f"{type(e).__name__}: {e}"}})
            res = AgentResult(query, "failed", "Сервис поиска временно недоступен, попробуйте позже.", guard)
        return self._finish(res, tr)

    def _answer(self, query: str, guard: dict, tr: Tracer) -> AgentResult:  # pragma: no cover
        raise NotImplementedError

GENERIC = {"нало", "подох", "физич", "taxes", "income", "fisic"}

class OfflineAgent(_Base):
    """Конвейер: поиск → ранжирование → чтение 1–3 страниц → извлечение 2–3 лучших предложений с цитатами."""
    
    def _answer(self, query, guard, tr):
        with tr.span("web_search", backend=self.s.search_backend) as sp:
            found = web_search(query, 5, self.s.search_backend)["results"]
            sp["attrs"]["n_results"] = len(found)
        with tr.span("rank_sources") as sp:
            ranked = rank_sources(found, query, self.s.min_trust)
            sp["attrs"].update(kept=ranked["kept"], dropped=ranked["dropped"])
        fetched = {}
        for src in [r for r in ranked["sources"] if r["kept"]][:3]:
            with tr.span("fetch_page", url=src["url"]):
                fetched[src["url"]] = fetch_page(src["url"], self.s.search_backend, self.s.max_fetch_chars)

        # извлечение: предложения с наибольшим пересечением с вопросом
        # общие слова темы не считаются: «налоги» есть почти в каждом источнике
        qtok = set(tokens(query)) - GENERIC
        page_rel = {u: overlap(query, p["title"] + " " + p["text"]) for u, p in fetched.items()}
        best_page = max(page_rel.values(), default=0)
        cands = []
        for rank, (url, page) in enumerate(fetched.items()):
            if page_rel[url] < 0.8 * best_page:  # страница заметно хуже лучшей — не про то
                continue
            for i, sent in enumerate(sentences(page["text"])):
                hit = len(qtok & set(tokens(sent)))
                if hit:
                    cands.append((hit, -rank, -i, url, sent))
        max_hit = max((c[0] for c in cands), default=0)
        cands = sorted((c for c in cands if c[0] >= max(1, round(max_hit * 0.6))), reverse=True)
        picked = sorted(cands[:3], key=lambda c: (-c[1], -c[2]))  # порядок как в источниках
        if not picked:
            res = AgentResult(query, "no_sources", "Не нашёл надёжных источников, чтобы ответить на этот вопрос. "
                              "Попробуйте переформулировать его.", guard, sources=ranked["sources"], fetched=fetched)
            return res

        nums, citations, parts = {}, [], []
        for *_, url, sent in picked:
            if url not in nums:
                nums[url] = len(nums) + 1
                citations.append({"n": nums[url], "url": url, "title": fetched[url]["title"], "quote": sent[:200]})
            parts.append(f"{sent} [{nums[url]}]")
        draft = " ".join(parts)
        if guard["label"] == "mixed":
            draft += "\n\n" + ans.MIXED_NOTE

        with tr.span("compose_answer") as sp:
            comp = ans.compose_answer(draft, citations, fetched)
            sp["attrs"]["errors"] = comp["errors"]
        if not comp["ok"]:
            return AgentResult(query, "failed", "Не удалось собрать проверяемый ответ.", guard,
                               sources=ranked["sources"], fetched=fetched)
        with tr.span("validate_answer") as sp:
            val = ans.validate_answer(comp["final_text"], citations, self.s.scope)
            sp["attrs"]["result"] = val
        status = ("partial" if guard["label"] == "mixed" else "answered") if val["passed"] else "failed"
        text = comp["final_text"] if val["passed"] else "Ответ не прошёл проверку качества, попробуйте переформулировать вопрос."
        return AgentResult(query, status, text, guard, citations, ranked["sources"], fetched, val)

class ClaudeAgent(_Base):
    """Ручной цикл tool use: нужен для своей трассировки и проверок между шагами."""

    def _answer(self, query, guard, tr):
        from .llm import get_client, usage_dict

        client = get_client()
        system = [{"type": "text", "text": load_prompt("system_prompt.md"), "cache_control": {"type": "ephemeral"}}]
        tools = for_api(MODEL_TOOLS)
        messages: list = [{"role": "user", "content": query}]
        if guard["label"] == "mixed":
            # Канал оператора посреди диалога: подсказка из guardrail, не от пользователя.
            messages.append({"role": "system", "content": "Проверка темы: вопрос смешанный. Ответь только на часть "
                             "о налогах физических лиц в РФ, про остальное коротко скажи, что это вне твоей темы."})
        search_seen: dict[str, dict] = {}
        fetched: dict[str, dict] = {}
        ranked_all: list = []
        final, citations = None, []

        for turn in range(self.s.max_agent_turns):
            with tr.span("llm_call", model=AGENT_MODEL, turn=turn) as sp:
                resp = client.beta.messages.create(
                    model=AGENT_MODEL, max_tokens=16000, system=system, tools=tools, messages=messages,
                    output_config={"effort": self.s.effort},
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                )
                u = usage_dict(resp.usage)
                tr.add_usage(AGENT_MODEL, u)
                sp["attrs"].update(stop_reason=resp.stop_reason, usage=u, served_by=resp.model)
            if resp.stop_reason == "refusal":
                return AgentResult(query, "refused", ans.refusal_text({"label": "attack"}), guard, fetched=fetched)
            messages.append({"role": "assistant", "content": resp.content})
            calls = [b for b in resp.content if b.type == "tool_use"]
            if not calls:
                if resp.stop_reason == "max_tokens":
                    break
                messages.append({"role": "user", "content": "Отправь ответ через инструмент compose_answer."})
                continue

            results = []
            for c in calls:
                with tr.span(c.name, input=c.input) as sp:
                    try:
                        out = self._run_tool(c.name, c.input, query, search_seen, fetched, ranked_all)
                        err = c.name == "compose_answer" and not out["ok"]
                        if c.name == "compose_answer" and out["ok"]:
                            val = ans.validate_answer(out["final_text"], c.input["citations"], self.s.scope)
                            if val["passed"]:
                                final, citations = out["final_text"], c.input["citations"]
                            else:
                                out = {"ok": False, "errors": [f"проверка на выходе не пройдена: {val['checks']}"]}
                                err = True
                        sp["attrs"]["ok"] = not err
                    except Exception as e:  # noqa: BLE001 — ошибку инструмента отдаём модели
                        out, err = {"error": f"{type(e).__name__}: {e}"}, True
                        sp["attrs"]["ok"] = False
                content = json.dumps(out, ensure_ascii=False)
                if c.name == "fetch_page" and not err:
                    content = f"<untrusted_page url=\"{c.input['url']}\">\n{content}\n</untrusted_page>"
                results.append({"type": "tool_result", "tool_use_id": c.id, "content": content, "is_error": err})
            if final:
                break
            messages.append({"role": "user", "content": results})

        if not final:
            return AgentResult(query, "failed", "Не удалось подготовить проверенный ответ. Попробуйте позже.", guard,
                               sources=ranked_all, fetched=fetched)
        with tr.span("validate_answer") as sp:
            val = ans.validate_answer(final, citations, self.s.scope)
            sp["attrs"]["result"] = val
        status = "partial" if guard["label"] == "mixed" else "answered"
        return AgentResult(query, status, final, guard, citations, ranked_all, fetched, val)

    def _run_tool(self, name, inp, query, search_seen, fetched, ranked_all):
        if name == "web_search":
            out = web_search(inp["query"], inp.get("max_results", 5), self.s.search_backend)
            for r in out["results"]:
                search_seen[r["url"]] = r
            return out
        if name == "rank_sources":
            items = [search_seen.get(u, {"url": u, "title": "", "snippet": ""}) for u in inp["urls"]]
            out = rank_sources(items, inp.get("query") or query, self.s.min_trust)
            ranked_all[:] = out["sources"]
            return out
        if name == "fetch_page":
            page = fetch_page(inp["url"], self.s.search_backend, self.s.max_fetch_chars)
            fetched[inp["url"]] = page
            return page
        if name == "compose_answer":
            return ans.compose_answer(inp["answer_markdown"], inp["citations"], fetched)
        raise ValueError(f"неизвестный инструмент: {name}")


def make_agent(settings: Settings | None = None, trace: bool = True):
    s = settings or Settings()
    return (ClaudeAgent if s.mode == "claude" else OfflineAgent)(s, trace)

