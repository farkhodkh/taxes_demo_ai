"""Ленивое создание клиента Claude API. В офлайн-режиме пакет anthropic не нужен. Удобно для тестирования"""
from __future__ import annotations

_client = None


def get_client():
    global _client
    if _client is None:
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Для режима claude установите пакет: pip install -r requirements.txt") from e
        # Ключ храним в окружнии (ANTHROPIC_API_KEY).
        _client = anthropic.Anthropic()
    return _client


def usage_dict(usage) -> dict:
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return {k: int(getattr(usage, k, 0) or 0) for k in keys}
