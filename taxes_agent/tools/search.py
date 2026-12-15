"""Инструмент web_search. Бэкенды: mock (офлайн-корпус), wikipedia (без ключа), yandex (YANDEX_SEARCH_API_KEY)."""
from __future__ import annotations

import html
import os
import pathlib
import re
import urllib.parse

from yandex_ai_studio_sdk import AIStudio

from ..mock_corpus import DOCS
from ..text import STOP, tokens
from . import http

def _lang(q: str) -> str:
    return "ru" if re.search(r"[а-яё]", q.lower()) else "en"

def search_mock(query: str, k: int) -> list[dict]:
    q = set(tokens(query))
    scored = []
    for d in DOCS:
        title, body = set(tokens(d["title"])), set(tokens(d["text"]))
        s = 2 * len(q & title) + len(q & body)
        if s:
            scored.append((s, d))
    scored.sort(key=lambda x: -x[0])
    return [{"url": d["url"], "title": d["title"], "snippet": d["text"][:220] + "…"} for _, d in scored[:k]]

def search_wikipedia(query: str, k: int, lang: str | None = None) -> list[dict]:
    """Полнотекстовый поиск Википедии требует всех слов; если пусто — повтор по ключевым словам."""
    lang = lang or _lang(query)
    out = _wiki_query(query, k, lang)
    if not out:
        words = [w for w in re.findall(r"[\w-]+", query.lower()) if w not in STOP and len(w) > 2]
        out = _wiki_query(" ".join(words[:3]), k, lang) if words else []
    return out

def _wiki_query(query: str, k: int, lang: str) -> list[dict]:
    params = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query, "format": "json",
                                     "srlimit": k, "utf8": 1})
    data = http.get_json(f"https://{lang}.wikipedia.org/w/api.php?{params}")
    out = []
    for r in data.get("query", {}).get("search", []):
        title = r["title"]
        snippet = html.unescape(re.sub(r"<[^>]+>", "", r.get("snippet", "")))
        out.append({"url": f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
                    "title": f"{title} — Википедия" if lang == "ru" else f"{title} — Wikipedia",
                    "snippet": snippet})
    return out

METADATA={}
PAGE=int("0" or "0")
GROUPS_ON_PAGE=int("20" or "0")
DOCS_IN_GROUP=int("1" or "0")
MAX_PASSAGES=int("4" or "0")

def yandex_search(query: str, k: int) -> list[dict]:
    key = os.environ.get("YANDEX_SEARCH_API_KEY")
    folder = os.environ.get("FOLDER_ID")
    search_type = os.environ.get("SEARCH_TYPE")
    family_mode = os.environ.get("FAMILY_MODE")
    fix_typo_mode = os.environ.get("FIX_TYPO_MODE")
    sort_mode = os.environ.get("SORT_MODE")
    group_pages = os.environ.get("GROUPS_ON_PAGE")
    region = os.environ.get("REGION")
    sort = os.environ.get("SORT_ORDER")
    group_name = os.environ.get("GROUP_MODE")
    localization = os.environ.get("LOCALIZATION")
    response_format = os.environ.get("RESPONSE_FORMAT")
    file_name = os.environ.get("RESULT_FILE_NAME")

    sdk = AIStudio(
        folder_id=folder,
        auth=key,
    )
    sdk.setup_default_logging()

    search = sdk.search_api.web(search_type).configure(
        family_mode=family_mode,
        fix_typo_mode=fix_typo_mode,
        sort_mode=sort_mode,
        groups_on_page=group_pages,
        region=region or None,
        metadata=METADATA or None,
        sort_order=sort,
        group_mode=group_name,
        docs_in_group=DOCS_IN_GROUP,
        max_passages=MAX_PASSAGES,
        localization=localization,
    )

    search_result = search.run(query, format=response_format, page=PAGE)

    return [
        {"url": r["url"], "title": r.get("title", ""), "snippet": html.unescape(re.sub(r"<[^>]+>", "", r.get("description", "")))}
                for r in search_result[:k]]

def web_search(query: str, max_results: int = 5, backend: str = "wikipedia") -> dict:
    """Поиск в интернете с поддержкой разных бэкендов."""
    if backend == "mock":
        results = search_mock(query, max_results)
    elif backend == "wikipedia":
        results = search_wikipedia(query, max_results)
    elif backend == "yandex":
        results = yandex_search(query, max_results)
    else:
        raise ValueError(f"Неизвестный бэкенд: {backend}")
    return {"results": results}
