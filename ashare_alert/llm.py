from __future__ import annotations

import json
import os
from typing import Any

from .config import Settings


def infer_sectors(global_markets: list[dict[str, Any]], candidates: list[dict[str, Any]], settings: Settings, warnings: list[str]) -> dict[str, Any]:
    if not settings.llm.enabled:
        return _fallback_oracle(global_markets, candidates, warnings + ["LLM disabled by settings."])

    provider = settings.llm.provider.lower()
    api_key = os.getenv("OPENAI_API_KEY") if provider == "openai" else os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        return _fallback_oracle(global_markets, candidates, warnings + [f"{provider} API key not configured; using rule-based oracle."])

    try:
        from openai import OpenAI  # type: ignore

        kwargs: dict[str, Any] = {"api_key": api_key, "timeout": settings.llm.timeout_seconds}
        if provider == "deepseek":
            kwargs["base_url"] = "https://api.deepseek.com"
        client = OpenAI(**kwargs)
        prompt = {
            "task": "根据外盘情绪和A股候选股，输出1-3个今日主攻题材和风险提示。只返回JSON。",
            "global_markets": global_markets,
            "top_candidates": candidates[:8],
        }
        response = client.chat.completions.create(
            model=settings.llm.model,
            messages=[
                {"role": "system", "content": "你是A股盘前预警系统，只做研究辅助，不提供自动交易指令。"},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
            temperature=0.2,
        )
        content = response.choices[0].message.content or ""
        parsed = json.loads(content)
        parsed.setdefault("warnings", warnings)
        parsed.setdefault("mode", f"{provider}:{settings.llm.model}")
        return parsed
    except Exception as exc:  # pragma: no cover - depends on external provider
        return _fallback_oracle(global_markets, candidates, warnings + [f"LLM unavailable, using rule-based oracle: {exc}"])


def _fallback_oracle(global_markets: list[dict[str, Any]], candidates: list[dict[str, Any]], warnings: list[str]) -> dict[str, Any]:
    sector_scores: dict[str, int] = {}
    for item in candidates:
        sector = item.get("sector") or "未分类"
        sector_scores[sector] = sector_scores.get(sector, 0) + int(item.get("score", 0))
    sectors = [
        {"name": name, "reason": "候选股综合评分靠前，需结合开盘承接验证。"}
        for name, _ in sorted(sector_scores.items(), key=lambda kv: kv[1], reverse=True)[:3]
    ]
    avg_global = 0.0
    if global_markets:
        avg_global = sum(float(x.get("change_pct", 0)) for x in global_markets) / len(global_markets)
    if avg_global > 0.3:
        market_view = "外盘偏暖，A股具备冲高动能，但追高仍需看承接。"
    elif avg_global < -0.3:
        market_view = "外盘偏弱，盘前预期谨慎，低吸纪律优先级提高。"
    else:
        market_view = "外盘中性，重点看昨日赚钱效应和核心题材开盘反馈。"
    return {
        "mode": "rule_fallback",
        "market_view": market_view,
        "sectors": sectors or [{"name": "观察为主", "reason": "候选数据不足。"}],
        "warnings": warnings,
    }

