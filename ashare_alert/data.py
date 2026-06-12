from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import signal
import shutil
from typing import Any

import pandas as pd

from .config import Settings


@dataclass
class DataBundle:
    global_markets: list[dict[str, Any]]
    hot_sectors: list[dict[str, Any]]
    candidates: pd.DataFrame
    history: pd.DataFrame
    ticks: pd.DataFrame
    warnings: list[str]
    data_sources: dict[str, str]


def prepare_default_files() -> None:
    watchlist = Path("config/watchlist.csv")
    watchlist_example = Path("config/watchlist.example.csv")
    if not watchlist.exists() and watchlist_example.exists():
        shutil.copyfile(watchlist_example, watchlist)


def _read_csv(path: str | Path) -> pd.DataFrame:
    return pd.read_csv(Path(path), dtype={"code": str})


def market_symbol(code: str) -> str | None:
    code = str(code).zfill(6)
    if code.startswith(("6", "9")):
        return f"sh{code}"
    if code.startswith(("0", "2", "3")):
        return f"sz{code}"
    return None


def _short_error(exc: Exception) -> str:
    text = str(exc).replace("\n", " ")
    for marker in ["HTTPSConnectionPool", "HTTPConnectionPool", "Failed to perform"]:
        if marker in text:
            return text[:220] + ("..." if len(text) > 220 else "")
    return text[:220] + ("..." if len(text) > 220 else "")


class _Timeout:
    def __init__(self, seconds: int):
        self.seconds = seconds
        self.previous: Any = None

    def __enter__(self) -> None:
        self.previous = signal.signal(signal.SIGALRM, self._handle)
        signal.alarm(self.seconds)

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, self.previous)

    @staticmethod
    def _handle(signum: int, frame: Any) -> None:
        raise TimeoutError("AkShare request timed out")


def _load_watchlist(path: str | Path) -> pd.DataFrame:
    file_path = Path(path)
    if not file_path.exists():
        file_path = Path("config/watchlist.example.csv")
    df = _read_csv(file_path)
    if "code" in df:
        df["code"] = df["code"].str.zfill(6)
    df["source_watchlist"] = True
    return df


def _sample_candidates(settings: Settings) -> pd.DataFrame:
    df = _read_csv(settings.data.market_sample_path)
    df["code"] = df["code"].str.zfill(6)
    df["source_market_hot"] = True
    return df


def _sample_hot_sectors(settings: Settings) -> list[dict[str, Any]]:
    df = _sample_candidates(settings)
    sectors: list[dict[str, Any]] = []
    for rank, (name, rows) in enumerate(df.groupby("sector"), start=1):
        leaders = rows.sort_values(["turnover_rate", "amount"], ascending=False).head(3)["name"].tolist()
        avg_change = round(float(pd.to_numeric(rows.get("close"), errors="coerce").mean() or 0), 2)
        sectors.append(
            {
                "rank": rank,
                "name": str(name),
                "type": "sample",
                "code": "",
                "change_pct": 0.0,
                "turnover_rate": round(float(pd.to_numeric(rows.get("turnover_rate"), errors="coerce").mean()), 2),
                "leader": leaders[0] if leaders else "",
                "leader_change_pct": 0.0,
                "heat_score": avg_change,
                "reason": f"样例数据板块；活跃候选包含：{'、'.join(leaders)}。",
            }
        )
    ranked = sorted(sectors, key=lambda x: x["heat_score"], reverse=True)[: settings.run.hot_sector_count]
    for idx, sector in enumerate(ranked, start=1):
        sector["rank"] = idx
    return ranked


def _normalize_sector_list(df: pd.DataFrame, board_type: str) -> pd.DataFrame:
    rename = {
        "板块名称": "name",
        "板块代码": "code",
        "涨跌幅": "change_pct",
        "换手率": "turnover_rate",
        "上涨家数": "up_count",
        "下跌家数": "down_count",
        "领涨股票": "leader",
        "领涨股票-涨跌幅": "leader_change_pct",
    }
    out = df.rename(columns={k: v for k, v in rename.items() if k in df.columns}).copy()
    for col in ["change_pct", "turnover_rate", "up_count", "down_count", "leader_change_pct"]:
        out[col] = pd.to_numeric(out.get(col, 0), errors="coerce").fillna(0)
    out["type"] = board_type
    breadth = out["up_count"] / (out["up_count"] + out["down_count"]).replace(0, pd.NA)
    breadth = pd.to_numeric(breadth, errors="coerce").fillna(0)
    out["heat_score"] = out["change_pct"] * 4 + out["turnover_rate"] * 0.8 + breadth * 10 + out["leader_change_pct"] * 0.8
    return out


def _akshare_hot_sectors(settings: Settings) -> tuple[list[dict[str, Any]] | None, list[str], str]:
    warnings: list[str] = []
    if not settings.data.use_akshare:
        return None, ["AkShare sector disabled by settings."], "sample_hot_sectors"
    try:
        import akshare as ak  # type: ignore

        with _Timeout(25):
            industry = _normalize_sector_list(ak.stock_board_industry_name_em(), "行业")
        with _Timeout(25):
            concept = _normalize_sector_list(ak.stock_board_concept_name_em(), "概念")
        combined = pd.concat([industry, concept], ignore_index=True, sort=False)
        combined = combined.dropna(subset=["name"]).drop_duplicates("name")
        combined = combined[~combined["name"].astype(str).str.contains("昨日|昨日连板|昨日涨停|打板", regex=True, na=False)]
        hot = combined.sort_values("heat_score", ascending=False).head(settings.run.hot_sector_count).reset_index(drop=True)
        sectors: list[dict[str, Any]] = []
        for idx, row in hot.iterrows():
            sectors.append(
                {
                    "rank": idx + 1,
                    "name": str(row.get("name", "")),
                    "type": str(row.get("type", "")),
                    "code": str(row.get("code", "")),
                    "change_pct": round(float(row.get("change_pct", 0)), 2),
                    "turnover_rate": round(float(row.get("turnover_rate", 0)), 2),
                    "leader": str(row.get("leader", "")),
                    "leader_change_pct": round(float(row.get("leader_change_pct", 0)), 2),
                    "heat_score": round(float(row.get("heat_score", 0)), 2),
                    "reason": (
                        f"{row.get('type', '')}板块涨幅{float(row.get('change_pct', 0)):.2f}%，"
                        f"换手{float(row.get('turnover_rate', 0)):.2f}%，领涨股{row.get('leader', '')}。"
                    ),
                }
            )
        return sectors, warnings, "akshare_sector"
    except Exception as exc:
        return None, [f"AkShare sector unavailable, using sample sectors: {_short_error(exc)}"], "sample_hot_sectors"


def _akshare_candidates(settings: Settings, report_date: str) -> tuple[pd.DataFrame | None, list[str]]:
    warnings: list[str] = []
    if not settings.data.use_akshare:
        return None, ["AkShare disabled by settings."]
    try:
        import akshare as ak  # type: ignore

        spot = ak.stock_zh_a_spot_em()
        rename = {
            "代码": "code",
            "名称": "name",
            "最新价": "last_price",
            "昨收": "prev_close",
            "今开": "open",
            "最高": "high",
            "最低": "low",
            "成交量": "volume",
            "成交额": "amount",
            "换手率": "turnover_rate",
            "总市值": "total_market_cap",
            "流通市值": "float_market_cap_raw",
        }
        spot = spot.rename(columns={k: v for k, v in rename.items() if k in spot.columns})
        required = {"code", "name", "last_price", "prev_close", "high", "low", "volume"}
        if not required.issubset(set(spot.columns)):
            return None, ["AkShare snapshot schema did not contain required columns; using samples."]
        spot["code"] = spot["code"].astype(str).str.zfill(6)
        spot["close"] = spot["last_price"]
        if "float_market_cap_raw" in spot:
            spot["float_market_cap_bil"] = pd.to_numeric(spot["float_market_cap_raw"], errors="coerce") / 100000000
        else:
            spot["float_market_cap_bil"] = 0.0
        if "turnover_rate" not in spot:
            spot["turnover_rate"] = 0.0
        spot["sector"] = "市场活跃"
        spot["limit_up_count"] = 0
        spot["consecutive_limit_count"] = 0
        spot["profit_pressure"] = 0.5
        spot["bias_pct"] = 0.0
        spot["source_market_hot"] = False
        active_index = spot.sort_values(["turnover_rate", "amount"], ascending=False).head(settings.run.candidate_limit * 2).index
        spot.loc[active_index, "source_market_hot"] = True
        return spot, warnings
    except Exception as exc:  # pragma: no cover - depends on external provider
        return None, [f"AkShare unavailable, using sample market data: {_short_error(exc)}"]


def _normalize_sector_cons(df: pd.DataFrame, sector: dict[str, Any]) -> pd.DataFrame:
    rename = {
        "代码": "code",
        "名称": "name",
        "最新价": "last_price",
        "涨跌幅": "change_pct",
        "涨跌额": "change_amount",
        "成交量": "volume",
        "成交额": "amount",
        "振幅": "amplitude",
        "最高": "high",
        "最低": "low",
        "今开": "open",
        "昨收": "prev_close",
        "换手率": "turnover_rate",
        "量比": "volume_ratio",
        "流通市值": "float_market_cap_raw",
    }
    out = df.rename(columns={k: v for k, v in rename.items() if k in df.columns}).copy()
    if "code" not in out or "name" not in out:
        return pd.DataFrame()
    out["code"] = out["code"].astype(str).str.zfill(6)
    for col in ["last_price", "change_pct", "volume", "amount", "high", "low", "open", "prev_close", "turnover_rate", "volume_ratio"]:
        out[col] = pd.to_numeric(out.get(col, 0), errors="coerce").fillna(0)
    out["close"] = out["last_price"]
    if "float_market_cap_raw" in out:
        out["float_market_cap_bil"] = pd.to_numeric(out["float_market_cap_raw"], errors="coerce").fillna(0) / 100000000
    else:
        out["float_market_cap_bil"] = 0.0
    out["sector"] = sector["name"]
    out["sector_type"] = sector["type"]
    out["sector_rank"] = sector["rank"]
    out["sector_heat_score"] = sector["heat_score"]
    out["sector_reason"] = sector["reason"]
    out["source_market_hot"] = True
    out["limit_up_count"] = (out["change_pct"] >= 9.8).astype(int)
    out["consecutive_limit_count"] = 0
    out["profit_pressure"] = 0.5
    out["bias_pct"] = out["change_pct"].clip(lower=0)
    return out


def _sector_candidates_from_akshare(sectors: list[dict[str, Any]], settings: Settings) -> tuple[pd.DataFrame | None, list[str], str]:
    warnings: list[str] = []
    if not sectors or not settings.data.use_akshare:
        return None, ["AkShare sector constituents disabled or empty."], "sample_sector_constituents"
    try:
        import akshare as ak  # type: ignore
    except Exception as exc:
        return None, [f"AkShare sector constituents unavailable: {exc}"], "sample_sector_constituents"

    frames: list[pd.DataFrame] = []
    for sector in sectors:
        try:
            with _Timeout(15):
                if sector.get("type") == "概念":
                    raw = ak.stock_board_concept_cons_em(symbol=sector["name"])
                else:
                    raw = ak.stock_board_industry_cons_em(symbol=sector["name"])
            normalized = _normalize_sector_cons(raw, sector)
            if normalized.empty:
                warnings.append(f"{sector['name']} 成分股字段不可识别，已跳过。")
                continue
            normalized["leader_bonus"] = (normalized["name"].astype(str) == str(sector.get("leader", ""))).astype(int)
            normalized["sector_stock_score"] = (
                normalized["change_pct"] * 3
                + normalized["turnover_rate"] * 1.2
                + normalized["volume_ratio"] * 2
                + normalized["leader_bonus"] * 20
                + (normalized["amount"] / 100000000).clip(upper=20) * 0.8
            )
            frames.append(
                normalized.sort_values("sector_stock_score", ascending=False)
                .head(settings.run.stocks_per_sector)
                .copy()
            )
        except Exception as exc:
            warnings.append(f"{sector['name']} 成分股获取失败：{_short_error(exc)}")
    if not frames:
        return None, warnings or ["No sector constituents available."], "sample_sector_constituents"
    result = pd.concat(frames, ignore_index=True, sort=False)
    return result, warnings, "akshare_sector_constituents"


def _sample_history(settings: Settings) -> pd.DataFrame:
    df = _read_csv(settings.data.history_sample_path)
    df["code"] = df["code"].str.zfill(6)
    df["date"] = pd.to_datetime(df["date"])
    return df


def _akshare_intraday(settings: Settings, codes: list[str]) -> tuple[pd.DataFrame | None, list[str], str]:
    warnings: list[str] = []
    if not settings.data.use_akshare:
        return None, ["AkShare intraday disabled by settings."], "sample_tick_data"
    try:
        import akshare as ak  # type: ignore
    except Exception as exc:
        return None, [f"AkShare intraday unavailable, using sample ticks: {exc}"], "sample_tick_data"

    frames: list[pd.DataFrame] = []
    failed: list[str] = []
    for code in codes:
        code = str(code).zfill(6)
        try:
            with _Timeout(12):
                raw = ak.stock_intraday_em(symbol=code)
            normalized = _normalize_intraday(raw, code, "stock_intraday_em")
            if normalized.empty:
                with _Timeout(12):
                    raw = ak.stock_zh_a_hist_min_em(symbol=code, period="1")
                normalized = _normalize_intraday(raw, code, "stock_zh_a_hist_min_em")
            if normalized.empty:
                failed.append(code)
            else:
                frames.append(normalized)
        except Exception:
            failed.append(code)
    if failed:
        warnings.append(f"AkShare intraday missing for {len(failed)} candidate(s); quant footprint may be incomplete.")
    if not frames:
        return None, warnings or ["AkShare intraday returned no usable rows; using sample ticks."], "sample_tick_data"
    return pd.concat(frames, ignore_index=True), warnings, "akshare_intraday"


def _normalize_intraday(raw: pd.DataFrame, code: str, source: str) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame()
    df = raw.copy()
    rename = {
        "时间": "time",
        "成交时间": "time",
        "日期时间": "time",
        "成交价": "price",
        "最新价": "price",
        "收盘": "price",
        "成交量": "volume",
        "手数": "volume",
        "成交额": "amount",
    }
    df = df.rename(columns={k: v for k, v in rename.items() if k in df.columns})
    if "time" not in df:
        return pd.DataFrame()
    if "price" not in df:
        for candidate in ["均价", "开盘"]:
            if candidate in df:
                df["price"] = df[candidate]
                break
    if "volume" not in df:
        return pd.DataFrame()
    out = pd.DataFrame(
        {
            "code": str(code).zfill(6),
            "time": df["time"].astype(str).str[-8:],
            "price": pd.to_numeric(df.get("price", 0), errors="coerce").fillna(0),
            "volume": pd.to_numeric(df.get("volume", 0), errors="coerce").fillna(0),
            "amount": pd.to_numeric(df.get("amount", 0), errors="coerce").fillna(0),
            "source": source,
        }
    )
    out = out[out["price"] > 0]
    return out


def _akshare_history(settings: Settings, codes: list[str], report_date: str) -> tuple[pd.DataFrame | None, list[str]]:
    warnings: list[str] = []
    if not settings.data.use_akshare:
        return None, ["AkShare history disabled by settings."]
    try:
        import akshare as ak  # type: ignore
    except Exception as exc:
        return None, [f"AkShare history unavailable, using sample history: {exc}"]

    end = pd.to_datetime(report_date, errors="coerce")
    if pd.isna(end):
        end = pd.Timestamp.today()
    start = end - pd.Timedelta(days=140)
    start_text = start.strftime("%Y%m%d")
    end_text = end.strftime("%Y%m%d")
    frames: list[pd.DataFrame] = []
    failed: list[str] = []
    for code in codes:
        try:
            hist = ak.stock_zh_a_hist(symbol=str(code).zfill(6), period="daily", start_date=start_text, end_date=end_text, adjust="")
            if hist is None or hist.empty:
                failed.append(code)
                continue
            rename = {
                "日期": "date",
                "开盘": "open",
                "最高": "high",
                "最低": "low",
                "收盘": "close",
                "成交量": "volume",
                "成交额": "amount",
            }
            hist = hist.rename(columns={k: v for k, v in rename.items() if k in hist.columns})
            required = {"date", "open", "high", "low", "close", "volume"}
            if not required.issubset(set(hist.columns)):
                failed.append(code)
                continue
            if "amount" not in hist:
                hist["amount"] = pd.to_numeric(hist["close"], errors="coerce") * pd.to_numeric(hist["volume"], errors="coerce")
            hist["code"] = str(code).zfill(6)
            frames.append(hist[["code", "date", "open", "high", "low", "close", "volume", "amount"]])
        except Exception:
            failed.append(code)
    if failed:
        warnings.append(f"AkShare history missing for {len(failed)} candidate(s); sample history will fill overlapping codes.")
    if not frames:
        return None, warnings or ["AkShare history returned no usable rows; using sample history."]
    result = pd.concat(frames, ignore_index=True)
    result["code"] = result["code"].astype(str).str.zfill(6)
    result["date"] = pd.to_datetime(result["date"])
    return result, warnings


def _sample_ticks(settings: Settings) -> pd.DataFrame:
    file_path = Path(settings.data.tick_sample_path)
    if not file_path.exists():
        return pd.DataFrame(columns=["code", "time", "price", "volume"])
    df = _read_csv(file_path)
    df["code"] = df["code"].str.zfill(6)
    return df


def fetch_leader_tick_sources(settings: Settings, codes: list[str], report_date: str) -> tuple[dict[str, dict[str, Any]], list[str]]:
    warnings: list[str] = []
    results: dict[str, dict[str, Any]] = {}
    if not settings.data.use_akshare:
        return results, ["AkShare leader tick fetch disabled by settings."]
    try:
        import akshare as ak  # type: ignore
    except Exception as exc:
        return results, [f"AkShare leader tick fetch unavailable: {_short_error(exc)}"]

    date_text = pd.to_datetime(report_date, errors="coerce")
    sina_date = date_text.strftime("%Y%m%d") if not pd.isna(date_text) else str(report_date).replace("-", "")

    for raw_code in codes:
        code = str(raw_code).zfill(6)
        symbol = market_symbol(code)
        entry: dict[str, Any] = {"tencent": None, "sina": None, "source_status": {}}
        if symbol is None:
            entry["source_status"]["tencent"] = "unsupported_market"
            entry["source_status"]["sina"] = "unsupported_market"
            warnings.append(f"{code} 不支持腾讯/新浪分笔符号，已跳过。")
            results[code] = entry
            continue

        try:
            with _Timeout(35):
                entry["tencent"] = ak.stock_zh_a_tick_tx_js(symbol=symbol)
            entry["source_status"]["tencent"] = "ok"
        except Exception as exc:
            entry["source_status"]["tencent"] = f"failed: {_short_error(exc)}"
            warnings.append(f"{code} 腾讯分笔获取失败：{_short_error(exc)}")

        try:
            with _Timeout(35):
                entry["sina"] = ak.stock_intraday_sina(symbol=symbol, date=sina_date)
            entry["source_status"]["sina"] = "ok"
        except Exception as exc:
            entry["source_status"]["sina"] = f"failed: {_short_error(exc)}"
            warnings.append(f"{code} 新浪分笔获取失败：{_short_error(exc)}")

        results[code] = entry

    return results, warnings


def _global_markets(settings: Settings) -> tuple[list[dict[str, Any]], list[str], str]:
    warnings: list[str] = []
    fallback = [
        {"symbol": "NASDAQ", "name": "纳斯达克", "change_pct": 0.0, "note": "外盘样例/中性"},
        {"symbol": "S&P500", "name": "标普500", "change_pct": 0.0, "note": "外盘样例/中性"},
        {"symbol": "A50", "name": "富时A50代理", "change_pct": 0.0, "note": "外盘样例/中性"},
    ]
    if not settings.data.use_yfinance:
        return fallback, ["YFinance disabled by settings."], "neutral_fallback"
    try:
        import yfinance as yf  # type: ignore

        tickers = {
            "^IXIC": "纳斯达克",
            "^GSPC": "标普500",
            "000001.SS": "上证指数代理",
            "GC=F": "黄金",
            "CL=F": "原油",
        }
        result: list[dict[str, Any]] = []
        for symbol, name in tickers.items():
            hist = yf.Ticker(symbol).history(period="5d")
            if hist.empty or len(hist) < 2:
                continue
            prev = float(hist["Close"].iloc[-2])
            last = float(hist["Close"].iloc[-1])
            change_pct = (last / prev - 1) * 100 if prev else 0.0
            result.append({"symbol": symbol, "name": name, "change_pct": round(change_pct, 2), "note": "YFinance"})
        if result:
            return result, warnings, "yfinance"
        return fallback, ["YFinance returned no usable data; using neutral fallback."], "neutral_fallback"
    except Exception as exc:  # pragma: no cover - depends on external provider
        return fallback, [f"YFinance unavailable, using neutral fallback: {exc}"], "neutral_fallback"


def load_data(settings: Settings, report_date: str) -> DataBundle:
    prepare_default_files()
    warnings: list[str] = []

    global_markets, global_warnings, global_source = _global_markets(settings)
    warnings.extend(global_warnings)

    hot_sectors, sector_warnings, sector_source = _akshare_hot_sectors(settings)
    warnings.extend(sector_warnings)
    if hot_sectors is None:
        hot_sectors = _sample_hot_sectors(settings)

    market, market_warnings = _akshare_candidates(settings, report_date)
    warnings.extend(market_warnings)
    market_source = "akshare"
    if market is None:
        market = _sample_candidates(settings)
        market_source = "sample_market_hotspots"

    sector_candidates, sector_candidate_warnings, sector_candidate_source = _sector_candidates_from_akshare(hot_sectors, settings)
    warnings.extend(sector_candidate_warnings)
    if sector_candidates is None:
        sector_candidates = _sample_candidates(settings)
        for sector in hot_sectors:
            sector_candidates.loc[sector_candidates["sector"] == sector["name"], "sector_rank"] = sector["rank"]
            sector_candidates.loc[sector_candidates["sector"] == sector["name"], "sector_reason"] = sector["reason"]
            sector_candidates.loc[sector_candidates["sector"] == sector["name"], "sector_type"] = sector["type"]
            sector_candidates.loc[sector_candidates["sector"] == sector["name"], "sector_heat_score"] = sector["heat_score"]
        sector_candidates["volume_ratio"] = 1.0
        sector_candidates["change_pct"] = (
            pd.to_numeric(sector_candidates["close"], errors="coerce") / pd.to_numeric(sector_candidates["prev_close"], errors="coerce") - 1
        ) * 100
        sector_candidates["sector_stock_score"] = (
            pd.to_numeric(sector_candidates["change_pct"], errors="coerce").fillna(0) * 3
            + pd.to_numeric(sector_candidates["turnover_rate"], errors="coerce").fillna(0) * 1.2
            + pd.to_numeric(sector_candidates["amount"], errors="coerce").fillna(0).div(100000000).clip(upper=20) * 0.8
        )
        sector_candidate_source = "sample_sector_constituents"

    watchlist = _load_watchlist(settings.data.watchlist_path)
    market["code"] = market["code"].astype(str).str.zfill(6)
    sector_candidates["code"] = sector_candidates["code"].astype(str).str.zfill(6)
    watchlist["code"] = watchlist["code"].astype(str).str.zfill(6)
    market = market.drop_duplicates("code", keep="first").set_index("code")
    candidates = sector_candidates.drop_duplicates(["sector", "code"], keep="first").copy()
    candidates["source_watchlist"] = False
    candidates = candidates.set_index("code", drop=False)
    watchlist = watchlist.drop_duplicates("code", keep="first").set_index("code")
    for code, watch_row in watchlist.iterrows():
        if code in candidates.index:
            for column, value in watch_row.items():
                if pd.notna(value):
                    candidates.loc[code, column] = value
            candidates.loc[code, "source_watchlist"] = True
    for column in market.columns:
        if column not in candidates.columns:
            candidates[column] = pd.NA
        mapped = candidates.index.map(market[column])
        candidates[column] = candidates[column].where(candidates[column].notna(), mapped)
    candidates = candidates.reset_index(drop=True)
    candidates["source_watchlist"] = candidates.get("source_watchlist", False).fillna(False).astype(bool)
    candidates["source_market_hot"] = candidates.get("source_market_hot", False).fillna(False).astype(bool)
    candidates["sector_rank"] = pd.to_numeric(candidates.get("sector_rank", 999), errors="coerce").fillna(999)
    candidates["sector_stock_score"] = pd.to_numeric(candidates.get("sector_stock_score", 0), errors="coerce").fillna(0)
    candidates["turnover_rate"] = pd.to_numeric(candidates.get("turnover_rate", 0), errors="coerce").fillna(0)
    candidates["amount"] = pd.to_numeric(candidates.get("amount", 0), errors="coerce").fillna(0)
    candidates = (
        candidates.sort_values(["sector_rank", "sector_stock_score", "source_watchlist", "turnover_rate", "amount"], ascending=[True, False, False, False, False])
        .head(settings.run.hot_sector_count * settings.run.stocks_per_sector)
        .reset_index(drop=True)
    )

    sample_history = _sample_history(settings)
    if "sample" in sector_candidate_source:
        history = sample_history
        history_source = "sample_daily_history"
    else:
        history, history_warnings = _akshare_history(settings, candidates["code"].astype(str).str.zfill(6).tolist(), report_date)
        warnings.extend(history_warnings)
        history_source = "akshare_daily"
        if history is None:
            history = sample_history
            history_source = "sample_daily_history"
        else:
            present = set(history["code"].astype(str).str.zfill(6))
            filler = sample_history[~sample_history["code"].astype(str).str.zfill(6).isin(present)]
            if not filler.empty:
                history = pd.concat([history, filler], ignore_index=True)
                history_source = "akshare_daily+sample_missing"
    if "sample" in sector_candidate_source:
        ticks = _sample_ticks(settings)
        tick_source = "sample_tick_data"
    else:
        ticks, tick_warnings, tick_source = _akshare_intraday(settings, candidates["code"].astype(str).str.zfill(6).tolist())
        warnings.extend(tick_warnings)
        if ticks is None:
            ticks = _sample_ticks(settings)
            tick_source = "sample_tick_data"
    return DataBundle(
        global_markets=global_markets,
        hot_sectors=hot_sectors,
        candidates=candidates,
        history=history,
        ticks=ticks,
        warnings=warnings,
        data_sources={
            "global_markets": global_source,
            "sectors": sector_source,
            "candidates": sector_candidate_source,
            "market_snapshot": market_source,
            "history": history_source,
            "ticks": tick_source,
        },
    )
