"""Cost helpers. Prices are per million tokens, in USD."""

from __future__ import annotations


def cost_from_tokens(tokens_in: int, tokens_out: int, price_per_million: dict[str, float]) -> float:
    return (tokens_in * price_per_million["input"] + tokens_out * price_per_million["output"]) / 1_000_000


def usd_to_inr(usd: float, rate_inr_per_usd: float) -> float:
    return round(usd * rate_inr_per_usd, 4)
