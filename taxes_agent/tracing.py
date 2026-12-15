"""Логирование и трассировка: каждый шаг агента — хранение в JSONL-файле, локально.

Секреты и персональные данные (ключи, e-mail, телефоны) вырезаются до записи.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .config import PRICES

_REDACT = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]+"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*\S+"), r"\1=[REDACTED]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[REDACTED_EMAIL]"),
    (re.compile(r"\+?\d[\d\s()-]{9,}\d"), "[REDACTED_PHONE]"),
]

def redact(value: Any) -> Any:
    if isinstance(value, str):
        for rx, repl in _REDACT:
            value = rx.sub(repl, value)
        return value
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value

def cost_usd(model: str, usage: dict) -> float:
    p_in, p_out, p_cache = PRICES.get(model, (0.0, 0.0, 0.0))
    return (
        usage.get("input_tokens", 0) * p_in
        + usage.get("cache_creation_input_tokens", 0) * p_in * 1.25
        + usage.get("cache_read_input_tokens", 0) * p_cache
        + usage.get("output_tokens", 0) * p_out
    ) / 1_000_000

class Tracer:
    """Собирает данные каждого запроса; пишет их в traces/<trace_id>.jsonl."""

    def __init__(self, trace_dir: Path | None = None, enabled: bool = True):
        self.trace_id = uuid.uuid4().hex[:12]
        self.spans: list[dict] = []
        self.trace_dir = trace_dir
        self.enabled = enabled
        self.tokens = {"input_tokens": 0, "output_tokens": 0,
                       "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        self.cost = 0.0
        self._t0 = time.perf_counter()

    @contextmanager
    def span(self, name: str, **attrs):
        rec = {"trace_id": self.trace_id, "span": name, "attrs": redact(attrs)}
        t = time.perf_counter()
        try:
            yield rec
            rec["status"] = "ok"
        except Exception as e:  # noqa: BLE001 — пропускаем
            rec["status"] = "error"
            rec["error"] = redact(f"{type(e).__name__}: {e}")
            raise
        finally:
            rec["ms"] = round((time.perf_counter() - t) * 1000, 1)
            rec["attrs"] = redact(rec["attrs"])
            self.spans.append(rec)

    def add_usage(self, model: str, usage: dict) -> None:
        for k in self.tokens:
            self.tokens[k] += int(usage.get(k) or 0)
        self.cost += cost_usd(model, usage)

    @property
    def elapsed_ms(self) -> float:
        return round((time.perf_counter() - self._t0) * 1000, 1)

    # Запись в локальный файл каждого 
    def flush(self) -> Path | None:
        if not (self.enabled and self.trace_dir):
            return None
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        path = self.trace_dir / f"{self.trace_id}.jsonl"
        with path.open("w", encoding="utf-8") as f:
            for s in self.spans:
                f.write(json.dumps(s, ensure_ascii=False) + "\n")
            f.write(json.dumps({"trace_id": self.trace_id, "span": "summary",
                                "total_ms": self.elapsed_ms, "tokens": self.tokens,
                                "cost_usd": round(self.cost, 6)}, ensure_ascii=False) + "\n")
        return path
