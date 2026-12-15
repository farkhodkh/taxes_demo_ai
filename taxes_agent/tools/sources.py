"""Инструмент rank_sources: фильтр и ранжирование источников по доверию и релевантности."""
from __future__ import annotations

import urllib.parse

from ..text import overlap

# (доверие, категория) по домену. Совпадение по суффиксу: "ru.wikipedia.org" → "wikipedia.org".

TRUST = {
    "ru.wikipedia.org": (1.0, "налоговая система России (обзорная статья)"),
    "ru.wikipedia.org": (1.0, "Налоговый кодекс Российской Федерации"),
    "ru.wikipedia.org": (1.0, "налоговые преступления в России"),
    "ru.wikipedia.org": (1.0, "системы налогообложения в России"),
    "ru.wikipedia.org": (1.0, "общая система налогообложения"),
    "ru.wikipedia.org": (1.0, "автоматизированная упрощённая система налогообложения"),
    "ru.wikipedia.org": (1.0, "спецналог"),
    "ru.wikipedia.org": (1.0, "объект налогообложения в России"),
    "ru.wikipedia.org": (1.0, "инвестиционный налоговый кредит"),
    "ru.wikipedia.org": (1.0, "ИНН — идентификационный номер налогоплательщика"),
    "ru.wikipedia.org": (1.0, "код иностранной организации"),
    "ru.wikipedia.org": (1.0, "ОГРНИП — регистрационный номер ИП"),
    "ru.wikipedia.org": (1.0, "налог на имущество организаций"),
    "ru.wikipedia.org": (1.0, "налог на игорный бизнес (Россия)"),
    "ru.wikipedia.org": (1.0, "специальные административные районы (Октябрьский, Русский)"),
    "ru.wikipedia.org": (1.0, "специализированный оператор связи"),
    "ru.wikipedia.org": (1.0, "индивидуальный инвестиционный счёт"),
    "ru.wikipedia.org": (1.0, "день работника налоговых органов"),
    "ru.wikipedia.org": (1.0, "специальные налоговые режимы (категория)"),
    "ru.wikipedia.org": (1.0, "федеральная налоговая служба (категория)"),
    "ru.wikipedia.org": (1.0, "федеральные налоги и сборы (категория)"),
    "ru.wikipedia.org": (1.0, "налоговое законодательство (общая статья)"),
}

DEFAULT = (0.5, "неизвестный сайт")

def trust_of(url: str) -> tuple[float, str]:
    host = (urllib.parse.urlparse(url).hostname or "").removeprefix("www.")
    if host.endswith(".edu") or host.endswith(".ac.uk"):
        return 0.9, "университет"
    if "forum" in host or host.startswith("forum."):
        return 0.2, "форум"
    if "shop" in host or "store" in host:
        return 0.1, "магазин"
    for dom, val in TRUST.items():
        if host == dom or host.endswith("." + dom):
            return val
    return DEFAULT


def rank_sources(results: list[dict], query: str, min_trust: float = 0.4) -> dict:
    ranked = []
    for r in results:
        trust, kind = trust_of(r["url"])
        rel = overlap(query, f"{r.get('title', '')} {r.get('snippet', '')}")
        score = round(0.6 * trust + 0.4 * rel, 3)
        ranked.append({**r, "trust": trust, "kind": kind, "relevance": round(rel, 2), "score": score,
                       "kept": trust >= min_trust})
    ranked.sort(key=lambda x: (-x["kept"], -x["score"]))
    return {"sources": ranked, "kept": sum(r["kept"] for r in ranked), "dropped": sum(not r["kept"] for r in ranked),
            "min_trust": min_trust}