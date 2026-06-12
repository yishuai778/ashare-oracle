from __future__ import annotations

from typing import Any

import pandas as pd


def classify_quant_footprint(ticks: pd.DataFrame, code: str) -> dict[str, str | float | list[str]]:
    sample = ticks[ticks["code"].astype(str).str.zfill(6) == str(code).zfill(6)].copy()
    if len(sample) < 5:
        return {"level": "数据不足，未评级", "score": 0.0, "reason": "缺少逐笔/分时成交样本", "signals": ["分时数据不足"]}

    sample["time_delta"] = pd.to_datetime(sample["time"], format="%H:%M:%S", errors="coerce").diff().dt.total_seconds()
    sample["price"] = pd.to_numeric(sample.get("price"), errors="coerce").fillna(0)
    interval_std_raw = sample["time_delta"].dropna().std()
    interval_std = 999.0 if pd.isna(interval_std_raw) else float(interval_std_raw)
    volume = pd.to_numeric(sample["volume"], errors="coerce").fillna(0)
    rounded = (volume / 100).round() * 100
    repeated_ratio = float(rounded.value_counts(normalize=True).iloc[0]) if not rounded.empty else 0.0

    score = 0.0
    if interval_std <= 3:
        score += 45
    elif interval_std <= 15:
        score += 25
    if repeated_ratio >= 0.6:
        score += 45
    elif repeated_ratio >= 0.35:
        score += 25

    signals: list[str] = []
    if interval_std <= 3 and repeated_ratio >= 0.35:
        signals.append("疑似TWAP/VWAP：成交间隔高度规则且手数重复")
    elif interval_std <= 15:
        signals.append("存在规则间隔成交，需观察是否为算法单")

    big_orders = sample[volume >= 10000]
    if not big_orders.empty:
        max_row = big_orders.loc[volume.loc[big_orders.index].idxmax()]
        signals.append(f"万手哥信号：{max_row['time']} 出现 {int(max_row['volume'])} 手级别成交")
        score += 15

    median_volume = float(volume[volume > 0].median() or 0)
    if len(sample) >= 8 and median_volume > 0:
        tail = sample.tail(max(5, min(20, len(sample) // 3))).copy()
        tail_volume = pd.to_numeric(tail["volume"], errors="coerce").fillna(0)
        price_start = float(tail["price"].iloc[0] or 0)
        price_end = float(tail["price"].iloc[-1] or 0)
        price_change = (price_end / price_start - 1) * 100 if price_start else 0.0
        volume_spike = float(tail_volume.max() / median_volume) if median_volume else 0.0
        if price_change >= 1.0 and volume_spike >= 2.0:
            signals.append(f"冲刺信号：尾段价格拉升{price_change:.2f}%，最大量能为中位数{volume_spike:.1f}倍")
            score += 15

    if not signals:
        signals.append("未见明显万手冲刺或规则算法单")

    if score >= 70:
        level = "量化高度参与"
    elif score >= 40:
        level = "量化温和共振"
    else:
        level = "纯主观资金运作"
    reason = f"固定间隔波动={interval_std:.1f}s，近似重复手数占比={repeated_ratio:.0%}，最大成交={int(volume.max())}手"
    return {"level": level, "score": round(min(score, 100), 2), "reason": reason, "signals": signals}


def normalize_tencent_ticks(raw: pd.DataFrame | None, code: str) -> pd.DataFrame:
    if raw is None or raw.empty:
        return _empty_tick_frame()
    df = raw.copy()
    required = {"成交时间", "成交价格", "成交量"}
    if not required.issubset(df.columns):
        return _empty_tick_frame()
    side = df.get("性质", "未知").astype(str)
    out = pd.DataFrame(
        {
            "code": str(code).zfill(6),
            "source": "tencent",
            "time": df["成交时间"].astype(str).str[-8:],
            "price": pd.to_numeric(df["成交价格"], errors="coerce"),
            "volume_hands": pd.to_numeric(df["成交量"], errors="coerce"),
            "amount": pd.to_numeric(df.get("成交金额", 0), errors="coerce"),
            "side": side.replace({"买盘": "买盘", "卖盘": "卖盘", "中性盘": "中性"}),
        }
    )
    return _clean_ticks(out)


def normalize_sina_ticks(raw: pd.DataFrame | None, code: str) -> pd.DataFrame:
    if raw is None or raw.empty:
        return _empty_tick_frame()
    df = raw.copy()
    required = {"ticktime", "price", "volume"}
    if not required.issubset(df.columns):
        return _empty_tick_frame()
    kind = df.get("kind", "未知").astype(str)
    side = kind.replace({"U": "买盘", "D": "卖盘", "E": "中性", "N": "中性"})
    out = pd.DataFrame(
        {
            "code": str(code).zfill(6),
            "source": "sina",
            "time": df["ticktime"].astype(str).str[-8:],
            "price": pd.to_numeric(df["price"], errors="coerce"),
            "volume_hands": pd.to_numeric(df["volume"], errors="coerce") / 100,
            "amount": pd.to_numeric(df.get("volume", 0), errors="coerce") * pd.to_numeric(df["price"], errors="coerce"),
            "side": side,
        }
    )
    return _clean_ticks(out)


def analyze_tick_advice(source_payload: dict[str, Any] | None, stock: dict[str, Any], big_order_threshold: int = 10000) -> dict[str, Any]:
    source_payload = source_payload or {}
    tencent = normalize_tencent_ticks(source_payload.get("tencent"), stock["code"])
    sina = normalize_sina_ticks(source_payload.get("sina"), stock["code"])
    primary_name = "tencent" if not tencent.empty else "sina" if not sina.empty else "none"
    primary = tencent if primary_name == "tencent" else sina if primary_name == "sina" else _empty_tick_frame()
    status = source_payload.get("source_status", {})

    result: dict[str, Any] = {
        "primary_source": primary_name,
        "source_status": {
            "tencent": status.get("tencent", "not_requested"),
            "sina": status.get("sina", "not_requested"),
        },
        "tencent_rows": int(len(tencent)),
        "sina_rows": int(len(sina)),
        "big_orders": [],
        "sprint_minutes": [],
        "risk_minutes": [],
        "phase_analysis": [],
        "quant_notes": [],
        "conclusion": "真实分笔不可用，不能据此给出盘中买卖建议。",
        "trade_advice": "等待真实分笔恢复；只参考日线支撑/压力，不做分笔级决策。",
    }
    if primary.empty:
        return result

    primary = primary.sort_values("time").reset_index(drop=True)
    big_orders = primary[primary["volume_hands"] >= big_order_threshold].sort_values("volume_hands", ascending=False).head(5)
    result["big_orders"] = [_tick_row(row) for _, row in big_orders.iterrows()]

    minute = _minute_summary(primary)
    median_volume = float(minute["volume_hands"].median()) if not minute.empty else 0.0
    if median_volume > 0:
        minute["volume_x"] = minute["volume_hands"] / median_volume
    else:
        minute["volume_x"] = 0.0
    sprint = minute[(minute["pct"] >= 0.5) & (minute["volume_x"] >= 2)].sort_values(["volume_x", "pct"], ascending=False).head(5)
    risk = minute[(minute["pct"] <= -0.5) & (minute["volume_x"] >= 2)].sort_values(["volume_x", "pct"], ascending=[False, True]).head(5)
    result["sprint_minutes"] = [_minute_row(row) for _, row in sprint.iterrows()]
    result["risk_minutes"] = [_minute_row(row) for _, row in risk.iterrows()]
    result["phase_analysis"] = _phase_analysis(primary, stock)

    result["quant_notes"] = _quant_notes(primary)
    result["conclusion"] = _tick_conclusion(result)
    result["trade_advice"] = _trade_advice(result, stock)
    return result


def _empty_tick_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=["code", "source", "time", "price", "volume_hands", "amount", "side"])


def _clean_ticks(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["price"] = pd.to_numeric(out["price"], errors="coerce")
    out["volume_hands"] = pd.to_numeric(out["volume_hands"], errors="coerce")
    out["amount"] = pd.to_numeric(out["amount"], errors="coerce").fillna(0)
    out = out.dropna(subset=["time", "price", "volume_hands"])
    out = out[(out["price"] > 0) & (out["volume_hands"] > 0)]
    out["volume_hands"] = out["volume_hands"].round().astype(int)
    out = out.drop_duplicates(["time", "price", "volume_hands", "side"]).sort_values("time").reset_index(drop=True)
    return out


def _minute_summary(ticks: pd.DataFrame) -> pd.DataFrame:
    if ticks.empty:
        return pd.DataFrame(columns=["minute", "open", "high", "low", "close", "volume_hands", "amount", "trades", "pct", "volume_x"])
    df = ticks.copy()
    df["minute"] = df["time"].str.slice(0, 5)
    grouped = (
        df.groupby("minute")
        .agg(
            open=("price", "first"),
            high=("price", "max"),
            low=("price", "min"),
            close=("price", "last"),
            volume_hands=("volume_hands", "sum"),
            amount=("amount", "sum"),
            trades=("price", "size"),
        )
        .reset_index()
    )
    grouped["pct"] = (grouped["close"] / grouped["open"] - 1) * 100
    return grouped


def _phase_analysis(ticks: pd.DataFrame, stock: dict[str, Any]) -> list[dict[str, Any]]:
    if ticks.empty:
        return []
    df = ticks.copy().sort_values("time")
    minute = _minute_summary(df)
    median_minute_volume = float(minute["volume_hands"].median()) if not minute.empty else 0.0
    phases = [
        ("开盘集合竞价", "09:15:00", "09:25:00"),
        ("10点前", "09:30:00", "10:00:00"),
        ("10:00-10:30", "10:00:00", "10:30:00"),
        ("午后盘", "13:00:00", "14:30:00"),
        ("尾盘集合竞价", "14:57:00", "15:00:00"),
    ]
    result: list[dict[str, Any]] = []
    for name, start, end in phases:
        part = df[(df["time"] >= start) & (df["time"] <= end)].copy()
        if part.empty and name == "开盘集合竞价":
            part = df[df["time"] < "09:30:00"].copy()
        if part.empty:
            result.append({"name": name, "available": False, "assessment": "该阶段无分笔数据。"})
            continue
        open_price = float(part["price"].iloc[0])
        close_price = float(part["price"].iloc[-1])
        high = float(part["price"].max())
        low = float(part["price"].min())
        pct = (close_price / open_price - 1) * 100 if open_price else 0.0
        volume = int(pd.to_numeric(part["volume_hands"], errors="coerce").fillna(0).sum())
        amount = int(pd.to_numeric(part["amount"], errors="coerce").fillna(0).sum())
        buy_volume = int(part.loc[part["side"] == "买盘", "volume_hands"].sum())
        sell_volume = int(part.loc[part["side"] == "卖盘", "volume_hands"].sum())
        net_volume = buy_volume - sell_volume
        minutes = max(1, len(part["time"].str.slice(0, 5).unique()))
        avg_minute_volume = volume / minutes
        volume_x = avg_minute_volume / median_minute_volume if median_minute_volume else 0.0
        result.append(
            {
                "name": name,
                "available": True,
                "open": round(open_price, 2),
                "close": round(close_price, 2),
                "high": round(high, 2),
                "low": round(low, 2),
                "pct": round(pct, 2),
                "volume_hands": volume,
                "amount": amount,
                "buy_volume_hands": buy_volume,
                "sell_volume_hands": sell_volume,
                "net_volume_hands": net_volume,
                "volume_x": round(volume_x, 2),
                "assessment": _phase_assessment(name, pct, volume_x, net_volume, stock, close_price),
            }
        )
    return _mark_opening_trap(result, stock)


def _phase_assessment(name: str, pct: float, volume_x: float, net_volume: int, stock: dict[str, Any], close_price: float) -> str:
    prev_close = float(stock.get("prev_close") or 0)
    if name == "开盘集合竞价":
        if prev_close and close_price >= prev_close * 1.02 and volume_x >= 2:
            return "高开放量，情绪强，但要看10点前是否继续承接，防止竞价诱多。"
        if prev_close and close_price <= prev_close * 0.98:
            return "竞价低开，先看水下承接，不急于追反弹。"
        return "竞价定价中性，后续重点看10点前方向选择。"
    if name == "尾盘集合竞价":
        if pct > 0 and net_volume > 0:
            return "尾盘有抢筹迹象，次日溢价预期提高。"
        if pct < 0 and net_volume < 0:
            return "尾盘卖压偏重，次日低开或分歧风险提高。"
        return "尾盘中性，未见明显抢筹或砸盘。"
    if pct >= 0.5 and net_volume >= 0 and volume_x >= 1.5:
        return "放量上行且买盘不弱，承接较强。"
    if pct >= 0.5 and net_volume < 0:
        return "价格上行但卖盘净流出，可能有拉高出货/诱多风险。"
    if pct <= -0.5 and net_volume < 0 and volume_x >= 1.5:
        return "放量下行，承接不足，需回避追涨。"
    if abs(pct) < 0.3 and net_volume >= 0:
        return "横盘但买盘不弱，属于承接观察。"
    if abs(pct) < 0.3 and net_volume < 0:
        return "横盘但卖压偏重，承接一般。"
    return "阶段信号中性，需结合支撑/压力和后续阶段确认。"


def _mark_opening_trap(phases: list[dict[str, Any]], stock: dict[str, Any]) -> list[dict[str, Any]]:
    by_name = {item["name"]: item for item in phases if item.get("available")}
    opening = by_name.get("开盘集合竞价")
    before_10 = by_name.get("10点前")
    if not opening or not before_10:
        return phases
    prev_close = float(stock.get("prev_close") or 0)
    if (
        prev_close
        and float(opening.get("close", 0)) >= prev_close * 1.02
        and float(before_10.get("pct", 0)) <= -0.5
        and int(before_10.get("net_volume_hands", 0)) < 0
    ):
        opening["assessment"] += " 10点前放量回落且卖盘占优，竞价诱多嫌疑较高。"
    elif float(before_10.get("pct", 0)) >= 0.5 and int(before_10.get("net_volume_hands", 0)) >= 0:
        opening["assessment"] += " 10点前延续走强，竞价有效性较好。"
    return phases


def _tick_row(row: pd.Series) -> dict[str, Any]:
    return {
        "time": str(row["time"]),
        "price": round(float(row["price"]), 2),
        "volume_hands": int(row["volume_hands"]),
        "amount": int(float(row.get("amount", 0) or 0)),
        "side": str(row.get("side", "未知")),
        "source": str(row.get("source", "")),
    }


def _minute_row(row: pd.Series) -> dict[str, Any]:
    return {
        "minute": str(row["minute"]),
        "open": round(float(row["open"]), 2),
        "close": round(float(row["close"]), 2),
        "pct": round(float(row["pct"]), 2),
        "volume_hands": int(row["volume_hands"]),
        "volume_x": round(float(row.get("volume_x", 0)), 2),
    }


def _quant_notes(ticks: pd.DataFrame) -> list[str]:
    if len(ticks) < 8:
        return ["分笔数量不足，无法判断疑似量化痕迹。"]
    dt = pd.to_datetime(ticks["time"], format="%H:%M:%S", errors="coerce")
    deltas = dt.diff().dt.total_seconds().dropna()
    interval_mode_ratio = 0.0
    interval_mode = None
    if not deltas.empty:
        counts = deltas.value_counts(normalize=True)
        interval_mode = float(counts.index[0])
        interval_mode_ratio = float(counts.iloc[0])
    volume = pd.to_numeric(ticks["volume_hands"], errors="coerce").fillna(0)
    repeated_ratio = float(volume.value_counts(normalize=True).iloc[0]) if not volume.empty else 0.0
    notes: list[str] = []
    if interval_mode is not None and interval_mode_ratio >= 0.5:
        notes.append(f"疑似固定采样/算法痕迹：{interval_mode:.0f}秒间隔占比{interval_mode_ratio:.0%}。")
    if repeated_ratio >= 0.08:
        notes.append(f"重复手数占比{repeated_ratio:.0%}，需留意拆单或盘口聚合影响。")
    if not notes:
        notes.append("未见明显重复手数或固定间隔异常。")
    return notes


def _tick_conclusion(result: dict[str, Any]) -> str:
    parts: list[str] = []
    phases = {item.get("name"): item for item in result.get("phase_analysis", []) if item.get("available")}
    for name in ["开盘集合竞价", "10点前", "10:00-10:30", "午后盘", "尾盘集合竞价"]:
        item = phases.get(name)
        if item:
            parts.append(f"{name}：{item.get('assessment')}")
    if result["big_orders"]:
        largest = result["big_orders"][0]
        parts.append(f"最大单 {largest['time']} {largest['volume_hands']}手 {largest['side']}。")
    if result["sprint_minutes"]:
        top = result["sprint_minutes"][0]
        parts.append(f"{top['minute']} 放量冲刺，分钟涨幅{top['pct']}%，量能{top['volume_x']}倍。")
    if result["risk_minutes"]:
        top = result["risk_minutes"][0]
        parts.append(f"{top['minute']} 放量回落，分钟跌幅{top['pct']}%，量能{top['volume_x']}倍。")
    if not parts:
        parts.append("未见明显万手大单或放量冲刺/砸盘分钟。")
    return "".join(parts)


def _trade_advice(result: dict[str, Any], stock: dict[str, Any]) -> str:
    price = float(stock.get("price") or 0)
    low_zone = stock.get("discipline", {}).get("low_buy_zone", [0, 0])
    sell_zone = stock.get("discipline", {}).get("sell_zone", [0, 0])
    s1 = float(stock.get("pivot", {}).get("s1", 0))
    risk_count = len(result.get("risk_minutes", []))
    sprint_count = len(result.get("sprint_minutes", []))
    big_buy = sum(1 for item in result.get("big_orders", []) if item.get("side") == "买盘")
    big_sell = sum(1 for item in result.get("big_orders", []) if item.get("side") == "卖盘")
    phases = {item.get("name"): item for item in result.get("phase_analysis", []) if item.get("available")}
    before_10 = phases.get("10点前", {})
    mid_1030 = phases.get("10:00-10:30", {})
    afternoon = phases.get("午后盘", {})
    close_auction = phases.get("尾盘集合竞价", {})

    if price and sell_zone and price >= float(sell_zone[0]):
        return "价格接近压力/高抛区，优先冲高减仓；若分时继续放量但不突破前高，禁止追高。"
    if before_10 and float(before_10.get("pct", 0)) < -0.5 and int(before_10.get("net_volume_hands", 0)) < 0:
        return "10点前承接偏弱，先不低吸；只有10:30后重新站回均价/关键支撑并放量，才考虑观察。"
    if mid_1030 and float(mid_1030.get("pct", 0)) >= 0.5 and int(mid_1030.get("net_volume_hands", 0)) >= 0:
        return "10:30前后有修复和承接，回踩S1/S2不破可观察低吸，接近压力位分批高抛。"
    if afternoon and float(afternoon.get("pct", 0)) <= -0.5 and int(afternoon.get("net_volume_hands", 0)) < 0:
        return "午后卖压扩大，尾盘不抢回则隔日风险偏高，盘中反弹优先减仓。"
    if close_auction and int(close_auction.get("net_volume_hands", 0)) < 0 and float(close_auction.get("pct", 0)) < 0:
        return "尾盘集合竞价卖压偏重，次日先按弱处理，不做隔夜乐观预期。"
    if risk_count >= 2 or big_sell > big_buy + 1:
        return "分笔卖压偏重，盘中反弹先看高抛；跌破S1或均价线不收回时回避低吸。"
    if sprint_count >= 2 and big_buy >= big_sell:
        return "分笔有放量冲刺和大单承接，回落到S1/S2或水下纪律区可观察低吸，追高仍需等承接。"
    if low_zone and price <= float(low_zone[1]):
        return "价格处于低吸观察区，只有出现大单承接或放量修复时才考虑试探，破S2放弃。"
    if s1 and price > s1:
        return "当前未到低吸安全区，等待回落到S1/S2或明确承接；冲高接近压力位按纪律高抛。"
    return "分笔信号中性，按支撑位低吸、压力位高抛执行，不做无承接追涨。"
