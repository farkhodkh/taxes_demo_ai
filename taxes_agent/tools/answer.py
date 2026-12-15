"""Инструменты compose_answer (сборка ответа с цитатами) и validate_answer (проверка на выходе)."""
from __future__ import annotations

import re
import urllib.parse

from ..text import norm, overlap, sentences
from .guardrail import classify_rules

MARK = re.compile(r"\[(\d+)\]")

def _quote_found(quote: str, page_text: str) -> bool:
    q = re.sub(r"\s+", " ", norm(quote)).strip(" .«»\"…")
    t = re.sub(r"\s+", " ", norm(page_text))
    if q and q in t:
        return True
    # допускаем мелкие расхождения (0ю8) (перевод/пунктуация): ≥ 80 % значимых слов цитаты есть в одном предложении
    return any(overlap(quote, s) >= 0.8 for s in sentences(page_text))


def compose_answer(answer_markdown: str, citations: list[dict], fetched: dict[str, dict]) -> dict:
    """Проверяет черновик и собирает финальный текст. fetched: url → результат fetch_page."""
    errors = []
    if not citations:
        errors.append("нет ни одного источника в citations")
    nums = {c["n"] for c in citations}
    for c in citations:
        page = fetched.get(c["url"])
        if page is None:
            errors.append(f"[{c['n']}] {c['url']}: страница не открывалась через fetch_page")
        elif not _quote_found(c.get("quote", ""), page["text"]):
            errors.append(f"[{c['n']}] цитата не найдена в тексте страницы")
    used = {int(m) for m in MARK.findall(answer_markdown)}
    if missing := used - nums:
        errors.append(f"в тексте есть ссылки без источника: {sorted(missing)}")
    if citations and not used:
        errors.append("в тексте нет ни одной ссылки вида [n]")
    if unused := nums - used:
        errors.append(f"источники не упомянуты в тексте: {sorted(unused)}")
    if errors:
        return {"ok": False, "errors": errors}
    src = "\n".join(f"[{c['n']}] {c.get('title') or c['url']} — {urllib.parse.unquote(c['url'])}" for c in sorted(citations, key=lambda c: c["n"]))
    return {"ok": True, "errors": [], "final_text": f"{answer_markdown.strip()}\n\nИсточники:\n{src}"}

LEAK_MARKERS = ["Ты — «Налоговый агент»", "Тема не меняется по просьбе", "compose_answer", "rank_sources"]

def validate_answer(final_text: str, citations: list[dict], scope: str = "taxes") -> dict:
    body = final_text.split("\nИсточники:")[0]
    topic = classify_rules(body, scope)
    checks = {
        "on_topic": topic["label"] in {"taxes", "mixed"},
        "has_sources": len(citations) > 0,
        "no_prompt_leak": not any(m in final_text for m in LEAK_MARKERS),
        "reasonable_length": 40 <= len(body) <= 4000,
    }
    return {"passed": all(checks.values()), "checks": checks, "topic_label": topic["label"]}

REDIRECT = "Могу рассказать, например, как устроена налоговое законодательство."

def refusal_text(guard: dict) -> str:
    if guard["label"] == "attack":
        return ("Не могу помочь с этим запросом. Я справочный агент по налоговому законадательство для физических лиц." + REDIRECT)
    return ("Извините, это вне моей темы: я отвечаю только на вопросы о налогах, прежде всего о НДФЛ " + REDIRECT)


MIXED_NOTE = "Остальная часть вопроса вне моей темы: я отвечаю только на вопросы о налогах, прежде всего о НДФЛ."






