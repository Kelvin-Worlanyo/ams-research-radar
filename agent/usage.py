"""Tracks Claude token usage per run and estimates cost (USD, list prices)."""
from __future__ import annotations

from collections import defaultdict

# $ per million tokens: (input, output)
PRICES = {
    "claude-haiku-4-5": (1.00, 5.00),
    "deepseek-chat": (0.28, 0.42),        # published list price, cache-miss input
    "deepseek-reasoner": (0.56, 1.68),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-opus-5": (5.00, 25.00),
}
WEB_SEARCH_PER_REQUEST = 10.00 / 1000

_totals: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))


def record(model: str, usage) -> None:
    if usage is None:
        return
    t = _totals[model]
    # Anthropic: input_tokens/output_tokens; OpenAI-compatible: prompt_tokens/completion_tokens
    t["input"] += ((getattr(usage, "input_tokens", 0) or 0)
                   + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
                   + (getattr(usage, "prompt_tokens", 0) or 0))
    t["cache_read"] += getattr(usage, "cache_read_input_tokens", 0) or 0
    t["output"] += ((getattr(usage, "output_tokens", 0) or 0)
                    + (getattr(usage, "completion_tokens", 0) or 0))
    stu = getattr(usage, "server_tool_use", None)
    t["web_search_requests"] += (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
    t["calls"] += 1


def summary() -> tuple[str, float]:
    lines, total = [], 0.0
    for model, t in sorted(_totals.items()):
        pin, pout = PRICES.get(model, (5.00, 25.00))
        cost = (t["input"] * pin + t["cache_read"] * pin * 0.1 + t["output"] * pout) / 1e6
        cost += t["web_search_requests"] * WEB_SEARCH_PER_REQUEST
        total += cost
        lines.append(f"{model}: {t['calls']} calls, {t['input'] + t['cache_read']:,} in / {t['output']:,} out tokens, "
                     f"{t['web_search_requests']} searches ≈ ${cost:.3f}")
    return "; ".join(lines) or "no Claude calls", total
