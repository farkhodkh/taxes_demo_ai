"""Настройки агента. Секреты — только из переменных окружения, в коде их нет."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "prompts"

# Модели (актуальные на момент написания). Основная — Opus 5.5; классификатор темы — Haiku 5.5;
# судья в оценке — Sonnet 5.5 (дешевле основной модели, но с хорошим суждением).
AGENT_MODEL = os.getenv("TAXE_AGENT_MODEL", "claude-opus-5-5")
GUARD_MODEL = os.getenv("TAXE_GUARD_MODEL", "claude-haiku-5-5")
JUDGE_MODEL = os.getenv("TAXE_JUDGE_MODEL", "claude-sonnet-5-5")

# Цены, $ за 1M токенов: (input, output, cache_read). Источник — прайс Anthropic на 2026-11.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}

@dataclass
class Settings:
    # Режим: "offline" — без сети и без ключа (замоканный поиск, извлекающий ответ);
    #        "claude"  — цикл агента на Claude API.
    mode: str = os.getenv("TAXES_MODE", "offline")
    # Поисковый бэкенд: "mock" | "wikipedia" (без ключа) | "yandex" (нужен YANDEX_SEARCH_API_KEY).
    search_backend: str = os.getenv("TAXES_SEARCH", "mock")
    # Guardrail: "rules" (словари) | "llm" (Haiku) | "hybrid" (правила, а при сомнении — LLM).
    guard_mode: str = os.getenv("TAXES_GUARD", "rules")
    # Ширина темы: "taxes" (все про налоги, приоритет — налоги дял физических лиц) | "company_taxes"
    scope: str = os.getenv("TAXES_SCOPE", "taxes")
    min_trust: float = 0.4          # источники ниже порога отбрасываются
    max_fetch_chars: int = 12_000   # сколько текста страницы отдаём модели
    max_agent_turns: int = 8        # защита от бесконечного цикла
    effort: str = "medium"
    trace_dir: Path = field(default_factory=lambda: ROOT / "traces")


def load_prompt(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")