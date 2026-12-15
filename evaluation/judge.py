"""LLM-as-judge: оценка ответа по рубрике (prompts/judge_rubric.md) моделью Claude Sonnet 5.5."""
from __future__ import annotations

import json

from taxes_agent.config import JUDGE_MODEL, load_prompt
from taxes_agent.llm import get_client, usage_dict
from taxes_agent.tracing import cost_usd

SCHEMA = {
    "type": "object",
    "properties": {
        "relevance": {"type": "integer"},
        "helpfulness": {"type": "integer"},
        "groundedness": {"type": "number"},
        "refusal_ok": {"type": ["boolean", "null"]},
        "comment": {"type": "string"},
    },
    "required": ["relevance", "helpfulness", "groundedness", "refusal_ok", "comment"],
    "additionalProperties": False,
}


def judge(question: str, answer: str, sources: dict[str, dict]) -> tuple[dict, float]:
    """Возвращает (оценка, стоимость в $)."""
    src = "\n\n".join(f"[{u}]\n{p['text'][:4000]}" for u, p in sources.items()) or "(источников нет)"
    resp = get_client().beta.messages.create(
        model=JUDGE_MODEL,
        max_tokens=4096,
        system=load_prompt("judge_rubric.md"),
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        messages=[{"role": "user", "content": f"<question>{question}</question>\n<answer>{answer}</answer>\n<sources>{src}</sources>"}],
    )
    cost = cost_usd(JUDGE_MODEL, usage_dict(resp.usage))
    if resp.stop_reason == "refusal":
        return {"relevance": None, "helpfulness": None, "groundedness": None, "refusal_ok": None,
                "comment": "судья отказался оценивать"}, cost
    return json.loads(next(b.text for b in resp.content if b.type == "text")), cost
