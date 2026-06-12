from __future__ import annotations

from typing import Any

import pandas as pd

from .config import FeeSettings, Settings
from .indicators import moving_average, pivot_points, rsi, vwap_approx
from .quant import classify_quant_footprint


def fee_breakeven_pct(fees: FeeSettings, trade_amount: float = 20000.0) -> float:
    commission = max(trade_amount * fees.commission_rate, fees.min_commission) * 2
    variable = trade_amount * (fees.stamp_tax_rate + fees.slippage_rate * 2)
    return round((commission + variable) / trade_amount * 100, 3)


def merge_candidate_sources(candidates: pd.DataFrame) -> pd.DataFrame:
    merged = candidates.copy()
    merged["code"] = merged["code"].astype(str).str.zfill(6)
    return merged.drop_duplicates("code", keep="first").reset_index(drop=True)


def _latest_history(history: pd.DataFrame, code: str, report_date: str) -> pd.DataFrame:
    rows = history[history["code"].astype(str).str.zfill(6) == str(code).zfill(6)].copy()
    if rows.empty:
        return rows
    rows["date"] = pd.to_datetime(rows["date"])
    date = pd.to_datetime(report_date)
    rows = rows[rows["date"] <= date].sort_values("date")
    return rows


def _score_candidate(row: pd.Series, hist: pd.DataFrame, settings: Settings) -> tuple[int, list[str], str]:
    score = 40
    risks: list[str] = []
    strategy = settings.strategy
    turnover = float(row.get("turnover_rate") or 0)
    float_cap = float(row.get("float_market_cap_bil") or 0)
    limit_count = float(row.get("limit_up_count") or 0)
    consecutive = float(row.get("consecutive_limit_count") or 0)
    profit_pressure = float(row.get("profit_pressure") or 0.5)
    bias = float(row.get("bias_pct") or 0)

    if strategy.turnover_min_pct <= turnover <= strategy.turnover_max_pct:
        score += 15
    else:
        risks.append("换手不在活跃舒适区")
    if strategy.float_market_cap_min_bil <= float_cap <= strategy.float_market_cap_max_bil:
        score += 12
    elif float_cap:
        risks.append("流通市值不在短线舒适区")
    if limit_count > 0:
        score += 8
    if consecutive > 0:
        score += 10
    if len(hist) >= 5:
        close = hist["close"]
        ma5 = moving_average(close, 5)
        ma10 = moving_average(close, 10)
        ma20 = moving_average(close, 20)
        if ma5 >= ma10 >= ma20 or ma5 >= ma10:
            score += 15
        else:
            risks.append("均线结构未形成强多头")
    if profit_pressure >= 0.65:
        score -= 8
        risks.append("昨日获利盘压力偏高")
    if bias >= 10:
        score -= 8
        risks.append("短期乖离偏高，追高风险增加")

    score = max(0, min(100, score))
    if score >= 82:
        rating = "板块先锋龙"
    elif score >= 70:
        rating = "趋势容量龙头"
    elif score >= 58:
        rating = "活跃备选"
    else:
        rating = "观察为主"
    return score, risks, rating


def _recommendation_reasons(row: pd.Series, score: int, rating: str, quant: dict[str, Any], discipline: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    sector_reason = row.get("sector_reason")
    if pd.notna(sector_reason) and str(sector_reason):
        reasons.append(str(sector_reason))
    sector_score = row.get("sector_stock_score")
    if pd.notna(sector_score):
        reasons.append(f"板块内热度分 {float(sector_score):.1f}，按涨幅、换手、量比、成交额和领涨加成排序靠前。")
    turnover = float(row.get("turnover_rate") or 0)
    volume_ratio = float(row.get("volume_ratio") or 0)
    if turnover > 0:
        reasons.append(f"换手率 {turnover:.2f}%，短线活跃度可跟踪。")
    if volume_ratio > 0:
        reasons.append(f"量比 {volume_ratio:.2f}，反映盘中资金活跃程度。")
    reasons.append(f"{rating}，综合评分 {score}/100。")
    reasons.append(f"低吸区间 {discipline['low_buy_zone'][0]:.2f}-{discipline['low_buy_zone'][1]:.2f}，压力/高抛区间 {discipline['sell_zone'][0]:.2f}-{discipline['sell_zone'][1]:.2f}。")
    for signal in quant.get("signals", [])[:2]:
        reasons.append(str(signal))
    return reasons


def _discipline(row: pd.Series, pivots: dict[str, float], settings: Settings, breakeven: float) -> dict[str, Any]:
    prev_close = float(row.get("prev_close") or row.get("close") or 0)
    close = float(row.get("close") or row.get("last_price") or prev_close)
    deep_buy = prev_close * (1 - settings.strategy.deep_water_buy_pct / 100)
    strict_buy = prev_close * (1 - settings.strategy.deep_water_strict_pct / 100)
    low_zone_low = min(strict_buy, pivots["s2"])
    low_zone_high = max(deep_buy, pivots["s1"])
    pressure = max(float(row.get("high") or close), close * (1 + settings.strategy.take_profit_pct / 100), pivots["r1"])
    target = max(pressure, close * (1 + settings.strategy.max_take_profit_pct / 100), pivots["r2"])

    buy_text = (
        f"低吸只看 {low_zone_low:.2f}-{low_zone_high:.2f}；"
        f"优先水下{settings.strategy.deep_water_buy_pct:.0f}%-{settings.strategy.deep_water_strict_pct:.0f}%、S1/S2或明确承接。"
    )
    sell_text = f"反弹接近 {pressure:.2f}-{target:.2f} 或前高/压力位，优先减仓或半仓轮动。"
    if settings.strategy.take_profit_pct <= breakeven:
        cost_text = f"理论T空间可能不足以覆盖约 {breakeven:.2f}% 成本，减少碎片化拆单。"
    else:
        cost_text = f"单次T价差需覆盖约 {breakeven:.2f}% 成本。"
    return {
        "low_buy_zone": [round(low_zone_low, 2), round(low_zone_high, 2)],
        "sell_zone": [round(pressure, 2), round(target, 2)],
        "buy_text": buy_text,
        "sell_text": sell_text,
        "cost_text": cost_text,
    }


def analyze_candidates(candidates: pd.DataFrame, history: pd.DataFrame, ticks: pd.DataFrame, settings: Settings, report_date: str) -> list[dict[str, Any]]:
    merged = merge_candidate_sources(candidates)
    results: list[dict[str, Any]] = []
    breakeven = fee_breakeven_pct(settings.fees)

    for _, row in merged.iterrows():
        code = str(row.get("code")).zfill(6)
        hist = _latest_history(history, code, report_date)
        if hist.empty:
            continue
        latest = hist.iloc[-1]
        enriched = row.copy()
        for col in ["open", "high", "low", "close", "volume", "amount"]:
            if not enriched.get(col) or pd.isna(enriched.get(col)):
                enriched[col] = latest[col]
        if not enriched.get("prev_close") or pd.isna(enriched.get("prev_close")):
            enriched["prev_close"] = hist.iloc[-2]["close"] if len(hist) > 1 else latest["close"]

        pivots = pivot_points(float(enriched["high"]), float(enriched["low"]), float(enriched["close"]))
        score, risks, rating = _score_candidate(enriched, hist, settings)
        quant = classify_quant_footprint(ticks, code)
        discipline = _discipline(enriched, pivots, settings, breakeven)
        reasons = _recommendation_reasons(enriched, score, rating, quant, discipline)
        close_series = hist["close"]
        prev_high = float(hist["high"].tail(6).max())
        result = {
            "code": code,
            "name": str(enriched.get("name", "")),
            "sector": str(enriched.get("sector", "未分类")),
            "sector_type": str(enriched.get("sector_type", "")) if pd.notna(enriched.get("sector_type", "")) else "",
            "sector_rank": int(enriched.get("sector_rank", 999)) if pd.notna(enriched.get("sector_rank", 999)) else 999,
            "sector_reason": str(enriched.get("sector_reason", "")) if pd.notna(enriched.get("sector_reason", "")) else "",
            "score": score,
            "rating": rating,
            "dragon_rank": "",
            "recommendation_reasons": reasons,
            "risks": risks or ["暂无明显结构性风险"],
            "price": round(float(enriched.get("close") or enriched.get("last_price")), 2),
            "prev_close": round(float(enriched.get("prev_close")), 2),
            "change_pct": round((float(enriched.get("close")) / float(enriched.get("prev_close")) - 1) * 100, 2),
            "pivot": pivots,
            "prev_high": round(prev_high, 2),
            "rsi": rsi(close_series),
            "vwap": vwap_approx(hist.tail(5)),
            "turnover_rate": round(float(enriched.get("turnover_rate") or 0), 2),
            "float_market_cap_bil": round(float(enriched.get("float_market_cap_bil") or 0), 2),
            "quant": quant,
            "discipline": discipline,
            "source_watchlist": bool(enriched.get("source_watchlist", False)) if pd.notna(enriched.get("source_watchlist", False)) else False,
            "note": str(enriched.get("note", "")) if not pd.isna(enriched.get("note", "")) else "",
        }
        results.append(result)

    return sorted(results, key=lambda x: x["score"], reverse=True)
