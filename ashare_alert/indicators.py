from __future__ import annotations

import pandas as pd


def pivot_points(high: float, low: float, close: float) -> dict[str, float]:
    p = (high + low + close) / 3
    return {
        "pivot": round(p, 4),
        "s1": round(2 * p - high, 4),
        "s2": round(p - (high - low), 4),
        "r1": round(2 * p - low, 4),
        "r2": round(p + (high - low), 4),
    }


def rsi(close: pd.Series, period: int = 14) -> float:
    values = pd.to_numeric(close, errors="coerce").dropna()
    if len(values) < 2:
        return 50.0
    delta = values.diff().dropna()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(period, min_periods=1).mean().iloc[-1]
    avg_loss = loss.rolling(period, min_periods=1).mean().iloc[-1]
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def vwap_approx(history: pd.DataFrame) -> float:
    if history.empty:
        return 0.0
    amount = pd.to_numeric(history.get("amount"), errors="coerce").fillna(0)
    volume = pd.to_numeric(history.get("volume"), errors="coerce").fillna(0)
    total_volume = volume.sum()
    if total_volume <= 0:
        return round(float(pd.to_numeric(history["close"], errors="coerce").iloc[-1]), 2)
    raw = float(amount.sum() / total_volume)
    last_close = float(pd.to_numeric(history["close"], errors="coerce").dropna().iloc[-1])
    if last_close > 0 and raw > last_close * 20:
        raw = raw / 100
    return round(raw, 2)


def moving_average(close: pd.Series, window: int) -> float:
    values = pd.to_numeric(close, errors="coerce").dropna()
    if values.empty:
        return 0.0
    return round(float(values.tail(window).mean()), 4)
