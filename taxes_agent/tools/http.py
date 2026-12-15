"""Безопасный HTTP GET: только http(s), без приватных адресов (защита от SSRF), лимит размера и таймаут."""
from __future__ import annotations

import ipaddress
import json
import socket
import urllib.parse
import urllib.error
import urllib.request
import time

UA = "ParrotSearchDemo/0.1 (demo agent; stdlib urllib)"  # без личных данных
MAX_BYTES = 2_000_000

def _check_url(url: str) -> None:
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("разрешены только http(s)-адреса")
    for info in socket.getaddrinfo(p.hostname, None):
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("адрес во внутренней сети запрещён")


def get(url: str, headers: dict | None = None, timeout: float = 10.0) -> tuple[str, str]:
    """Возвращает (content_type, text)."""
    _check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — схема проверена выше
                ctype = r.headers.get("Content-Type", "")
                raw = r.read(MAX_BYTES)
                charset = r.headers.get_content_charset() or "utf-8"
            return ctype, raw.decode(charset, errors="replace")
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt:  # одна вежливая повторная попытка при 429
                raise
            time.sleep(min(float(e.headers.get("Retry-After") or 2), 5))
    raise RuntimeError("unreachable")


def get_json(url: str, headers: dict | None = None) -> dict:
    return json.loads(get(url, headers)[1])