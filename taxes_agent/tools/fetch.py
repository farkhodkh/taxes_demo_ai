"""Инструмент fetch_page: загрузка страницы и извлечение чистого текста."""
from __future__ import annotations

import re
import urllib.parse
from html.parser import HTMLParser

from ..mock_corpus import BY_URL
from . import http

class _Text(HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "header", "aside", "noscript", "form", "svg"}

    def __init__(self):
        super().__init__()
        self.parts, self.title, self._skip, self._in_title = [], "", 0, False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        self._in_title = tag == "title"

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag in ("p", "li", "h1", "h2", "h3", "tr", "div"):
            self.parts.append("\n")
        self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)

def _html_to_text(markup: str) -> tuple[str, str]:
    p = _Text()
    p.feed(markup)
    text = re.sub(r"[ \t]+", " ", "".join(p.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return p.title.strip(), text


def _fetch_wikipedia(url: str) -> tuple[str, str]:
    u = urllib.parse.urlparse(url)
    title = urllib.parse.unquote(u.path.split("/wiki/", 1)[1])
    params = urllib.parse.urlencode({"action": "query", "prop": "extracts", "explaintext": 1, "titles": title,
                                     "format": "json", "redirects": 1})
    data = http.get_json(f"{u.scheme}://{u.netloc}/w/api.php?{params}")
    page = next(iter(data["query"]["pages"].values()))
    return page.get("title", title), page.get("extract", "")


def fetch_page(url: str, backend: str = "mock", max_chars: int = 12_000) -> dict:
    if backend == "mock":
        doc = BY_URL.get(url) or BY_URL.get(urllib.parse.unquote(url))
        if not doc:
            raise LookupError(f"страница не найдена в демо-корпусе: {url}")
        title, text = doc["title"], doc["text"]
    elif "wikipedia.org/wiki/" in url:
        title, text = _fetch_wikipedia(url)
    else:
        ctype, body = http.get(url)
        if "html" not in ctype and "text" not in ctype:
            raise ValueError(f"неподдерживаемый тип содержимого: {ctype}")
        title, text = _html_to_text(body) if "html" in ctype else ("", body)
    return {"url": url, "title": title, "text": text[:max_chars], "chars": len(text),
            "truncated": len(text) > max_chars}
