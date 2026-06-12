from __future__ import annotations

from pathlib import Path
import re
import signal
from typing import Any

import pandas as pd

from .config import Settings


POSITIVE_WORDS = [
    "利好",
    "政策",
    "支持",
    "鼓励",
    "批复",
    "通过",
    "发布",
    "突破",
    "订单",
    "中标",
    "合作",
    "签约",
    "涨价",
    "扩产",
    "回购",
    "并购",
    "业绩预增",
    "上调",
    "大涨",
    "新高",
]

NEGATIVE_WORDS = [
    "利空",
    "下调",
    "处罚",
    "调查",
    "侵权",
    "减持",
    "亏损",
    "暴跌",
    "取消",
    "终止",
    "风险",
    "禁令",
    "净流出",
    "流出",
]

MAJOR_WORDS = [
    "国务院",
    "发改委",
    "工信部",
    "财政部",
    "国家能源局",
    "央行",
    "证监会",
    "重大",
    "首次",
    "突破",
    "万亿",
    "千亿",
    "英伟达",
    "微软",
    "OpenAI",
    "台积电",
    "特斯拉",
]

SECTOR_KEYWORDS = {
    "算力": ["算力", "AI", "人工智能", "大模型", "服务器", "GPU", "英伟达", "数据中心", "光模块", "CPO", "液冷"],
    "硬件": ["芯片", "半导体", "PCB", "服务器", "存储", "光模块", "CPO", "英伟达"],
    "租赁": ["算力租赁", "数据中心", "云计算", "智算中心", "液冷"],
    "低空": ["低空经济", "飞行汽车", "eVTOL", "无人机", "通航", "空域", "适航"],
    "电力": ["电力", "电网", "绿电", "火电", "煤电", "储能", "容量电价", "电改", "虚拟电厂"],
    "新能源": ["新能源", "光伏", "风电", "储能", "锂电", "充电桩"],
    "机器人": ["机器人", "人形机器人", "减速器", "伺服", "传感器"],
    "消费电子": ["消费电子", "手机", "苹果", "MR", "AR", "VR", "端侧AI"],
    "医药": ["医药", "创新药", "医保", "药审", "临床", "疫苗"],
    "证券": ["证券", "券商", "资本市场", "并购重组", "成交额"],
}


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
        raise TimeoutError("news request timed out")


def collect_and_analyze_news(
    settings: Settings,
    report_date: str,
    sectors: list[dict[str, Any]],
    stocks: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[str], str]:
    if not settings.news.enabled:
        return _empty_news_analysis("新闻模块已关闭。"), ["News module disabled by settings."], "news_disabled"
    news, warnings, source = fetch_news(settings, report_date, stocks)
    analysis = analyze_news(news, sectors, stocks, settings)
    analysis["source"] = source
    analysis["warnings"] = warnings
    return analysis, warnings, source


def fetch_news(settings: Settings, report_date: str, stocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str], str]:
    warnings: list[str] = []
    frames: list[pd.DataFrame] = []
    source_status: dict[str, str] = {}
    if settings.data.use_akshare:
        try:
            import akshare as ak  # type: ignore

            for name, func, kwargs in [
                ("财联社电报", ak.stock_info_global_cls, {"symbol": "重点"}),
                ("东方财富快讯", ak.stock_info_global_em, {}),
                ("富途全球快讯", ak.stock_info_global_futu, {}),
                ("新浪7x24", ak.stock_info_global_sina, {}),
                ("同花顺直播", ak.stock_info_global_ths, {}),
            ]:
                try:
                    with _Timeout(15):
                        raw = func(**kwargs)
                    normalized = _normalize_news_frame(raw, name, "global")
                    if not normalized.empty:
                        frames.append(normalized)
                    source_status[name] = f"ok:{len(normalized)}"
                except Exception as exc:
                    source_status[name] = f"failed:{_short_error(exc)}"
                    warnings.append(f"{name} 新闻获取失败：{_short_error(exc)}")

            date_text = pd.to_datetime(report_date, errors="coerce")
            cctv_date = date_text.strftime("%Y%m%d") if not pd.isna(date_text) else str(report_date).replace("-", "")
            try:
                with _Timeout(12):
                    raw = ak.news_cctv(date=cctv_date)
                normalized = _normalize_news_frame(raw, "央视新闻联播", "domestic_policy")
                if not normalized.empty:
                    frames.append(normalized)
                source_status["央视新闻联播"] = f"ok:{len(normalized)}"
            except Exception as exc:
                source_status["央视新闻联播"] = f"failed:{_short_error(exc)}"
                warnings.append(f"央视新闻联播获取失败：{_short_error(exc)}")

            stock_targets = [s for s in stocks if s.get("dragon_rank") in {"龙1", "龙2"}]
            if not stock_targets:
                stock_targets = stocks
            for stock in stock_targets[: max(0, settings.run.hot_sector_count * 2)]:
                code = str(stock.get("code", "")).zfill(6)
                if not re.fullmatch(r"\d{6}", code):
                    continue
                try:
                    with _Timeout(10):
                        raw = ak.stock_news_em(symbol=code)
                    normalized = _normalize_news_frame(raw, f"东方财富个股新闻:{code}", "stock")
                    if not normalized.empty:
                        normalized["matched_code"] = code
                        frames.append(normalized.head(settings.news.max_stock_news_per_code))
                    source_status[f"个股新闻:{code}"] = f"ok:{len(normalized)}"
                except Exception as exc:
                    source_status[f"个股新闻:{code}"] = f"failed:{_short_error(exc)}"
                    warnings.append(f"{code} 个股新闻获取失败：{_short_error(exc)}")
        except Exception as exc:
            warnings.append(f"AkShare news unavailable: {_short_error(exc)}")
    else:
        warnings.append("AkShare news disabled by settings.")

    if frames:
        combined = pd.concat(frames, ignore_index=True, sort=False)
        combined = combined.drop_duplicates(["title", "source"]).head(settings.news.max_items)
        items = combined.to_dict("records")
        for item in items:
            item["source_status"] = source_status
        return items, warnings, "akshare_news"

    sample = _sample_news(settings)
    if sample:
        warnings.append("News sources unavailable, using sample news.")
        return sample, warnings, "sample_news"
    return [], warnings + ["News sources unavailable and no sample news found."], "news_unavailable"


def analyze_news(
    items: list[dict[str, Any]],
    sectors: list[dict[str, Any]],
    stocks: list[dict[str, Any]],
    settings: Settings | None = None,
) -> dict[str, Any]:
    sector_rows: list[dict[str, Any]] = []
    stock_rows: list[dict[str, Any]] = []
    for sector in sectors:
        keywords = _sector_keywords(sector, [s for s in stocks if s.get("sector") == sector.get("name")])
        matched = [_score_news_item(item, keywords) for item in items]
        matched = [row for row in matched if row["matched"]]
        positive = [row for row in matched if row["sentiment"] == "positive"]
        negative = [row for row in matched if row["sentiment"] == "negative"]
        score = sum(float(row["score"]) for row in matched)
        sector_rows.append(
            {
                "sector": sector.get("name", ""),
                "rank": sector.get("rank", 999),
                "news_count": len(matched),
                "positive_count": len(positive),
                "risk_count": len(negative),
                "score": round(score, 2),
                "keywords": keywords[:12],
                "top_news": [_compact_news(row["item"], row["sentiment"], row["score"], row["matched_keywords"]) for row in sorted(matched, key=lambda x: x["score"], reverse=True)[:3]],
            }
        )

    sector_heat = sorted(sector_rows, key=lambda x: (x["score"], x["news_count"]), reverse=True)
    sector_by_name = {row["sector"]: row for row in sector_heat}

    threshold = settings.news.major_benefit_threshold if settings else 8.0
    for stock in stocks:
        stock_keywords = [str(stock.get("code", "")).zfill(6), str(stock.get("name", ""))]
        sector = str(stock.get("sector", ""))
        sector_row = sector_by_name.get(sector, {})
        direct = [_score_news_item(item, stock_keywords) for item in items]
        direct = [row for row in direct if row["matched"]]
        score = sum(float(row["score"]) + 4 for row in direct)
        direct_has_catalyst = any(row["sentiment"] == "positive" or _has_major_word(row["item"]) for row in direct)
        if direct and not direct_has_catalyst:
            score = min(score, threshold * 0.75)
        if not direct and sector_row.get("score", 0) >= threshold:
            score = min(float(sector_row.get("score", 0)) / 2, 12.0)
        sentiment = "positive"
        if direct and any(row["sentiment"] == "negative" for row in direct):
            sentiment = "negative"
            score = max(0.0, score - 6)
        level = _benefit_level(score, bool(direct), threshold, direct_has_catalyst)
        matched_news = sorted(direct, key=lambda x: x["score"], reverse=True)[:3]
        if not matched_news and sector_row.get("top_news"):
            matched_news = [{"item": item, "sentiment": item.get("sentiment", "neutral"), "score": item.get("score", 0), "matched_keywords": item.get("matched_keywords", [])} for item in sector_row.get("top_news", [])[:2]]
        if level != "无明显新闻催化":
            stock_rows.append(
                {
                    "code": str(stock.get("code", "")).zfill(6),
                    "name": stock.get("name", ""),
                    "sector": sector,
                    "dragon_rank": stock.get("dragon_rank", ""),
                    "level": level if sentiment != "negative" else "新闻风险",
                    "score": round(score, 2),
                    "reason": _stock_news_reason(level, bool(direct), sector, sentiment),
                    "matched_news": [_compact_news(row["item"], row["sentiment"], row["score"], row["matched_keywords"]) for row in matched_news],
                }
            )

    stock_benefits = sorted(stock_rows, key=lambda x: x["score"], reverse=True)
    return {
        "items_count": len(items),
        "sector_heat": sector_heat,
        "stock_benefits": stock_benefits,
        "top_news": [_compact_news(item, _sentiment(item), _base_news_score(item), []) for item in sorted(items, key=_base_news_score, reverse=True)[:8]],
    }


def attach_news_to_report(sectors: list[dict[str, Any]], news_analysis: dict[str, Any]) -> None:
    heat_by_sector = {item.get("sector"): item for item in news_analysis.get("sector_heat", [])}
    benefits_by_code = {item.get("code"): item for item in news_analysis.get("stock_benefits", [])}
    for sector in sectors:
        sector["news_heat"] = heat_by_sector.get(sector.get("name"), {})
        for stock in sector.get("stocks", []):
            stock["news_benefit"] = benefits_by_code.get(str(stock.get("code", "")).zfill(6), {})


def _normalize_news_frame(raw: pd.DataFrame | None, source: str, scope: str) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=["time", "title", "content", "source", "scope", "url"])
    df = raw.copy()
    title_col = _first_existing(df, ["标题", "新闻标题", "title", "Title", "内容", "摘要"])
    content_col = _first_existing(df, ["内容", "摘要", "新闻内容", "content", "summary"])
    time_col = _first_existing(df, ["发布时间", "发布日期", "时间", "datetime", "date", "Date"])
    url_col = _first_existing(df, ["链接", "新闻链接", "url", "URL"])
    if title_col is None:
        text_cols = [col for col in df.columns if df[col].dtype == object]
        if not text_cols:
            return pd.DataFrame(columns=["time", "title", "content", "source", "scope", "url"])
        title_col = text_cols[0]
    out = pd.DataFrame(
        {
            "time": df[time_col].astype(str) if time_col else "",
            "title": df[title_col].astype(str),
            "content": df[content_col].astype(str) if content_col else df[title_col].astype(str),
            "source": source,
            "scope": scope,
            "url": df[url_col].astype(str) if url_col else "",
        }
    )
    out["title"] = out["title"].str.replace(r"\s+", " ", regex=True).str.strip()
    out["content"] = out["content"].str.replace(r"\s+", " ", regex=True).str.strip()
    out = out[out["title"].str.len() > 4]
    return out


def _sample_news(settings: Settings) -> list[dict[str, Any]]:
    path = Path(settings.data.news_sample_path)
    if not path.exists():
        return []
    df = pd.read_csv(path, dtype=str).fillna("")
    return _normalize_news_frame(df, "sample_news", "sample").to_dict("records")


def _first_existing(df: pd.DataFrame, columns: list[str]) -> str | None:
    for column in columns:
        if column in df.columns:
            return column
    return None


def _short_error(exc: Exception) -> str:
    text = str(exc).replace("\n", " ")
    return text[:180] + ("..." if len(text) > 180 else "")


def _sector_keywords(sector: dict[str, Any], stocks: list[dict[str, Any]]) -> list[str]:
    name = str(sector.get("name", ""))
    keywords = [name]
    for key, values in SECTOR_KEYWORDS.items():
        if key in name:
            keywords.extend(values)
    for stock in stocks:
        if stock.get("name"):
            keywords.append(str(stock["name"]))
    cleaned = []
    for keyword in keywords:
        keyword = keyword.strip()
        if keyword and keyword not in cleaned:
            cleaned.append(keyword)
    return cleaned


def _score_news_item(item: dict[str, Any], keywords: list[str]) -> dict[str, Any]:
    text = f"{item.get('title', '')} {item.get('content', '')}"
    matched = [kw for kw in keywords if kw and kw.lower() in text.lower()]
    sentiment = _sentiment(item)
    score = _base_news_score(item)
    if matched:
        score += len(matched) * 2
    if sentiment == "negative":
        score = max(1.0, score - 3)
    return {"matched": bool(matched), "matched_keywords": matched[:8], "sentiment": sentiment, "score": round(score, 2), "item": item}


def _sentiment(item: dict[str, Any]) -> str:
    text = f"{item.get('title', '')} {item.get('content', '')}"
    pos = sum(1 for word in POSITIVE_WORDS if word.lower() in text.lower())
    neg = sum(1 for word in NEGATIVE_WORDS if word.lower() in text.lower())
    if neg > pos:
        return "negative"
    if pos > 0:
        return "positive"
    return "neutral"


def _base_news_score(item: dict[str, Any]) -> float:
    text = f"{item.get('title', '')} {item.get('content', '')}"
    score = 1.0
    score += sum(1.5 for word in POSITIVE_WORDS if word.lower() in text.lower())
    score += sum(2.0 for word in MAJOR_WORDS if word.lower() in text.lower())
    if _sentiment(item) == "negative":
        score += 1.0
    if str(item.get("scope", "")) in {"domestic_policy", "stock"}:
        score += 1.0
    return round(score, 2)


def _benefit_level(score: float, direct: bool, threshold: float, direct_has_catalyst: bool = True) -> str:
    if score >= threshold and direct and direct_has_catalyst:
        return "重大直接利好"
    if score >= threshold:
        return "重大板块映射利好"
    if score >= max(4.0, threshold * 0.55):
        return "一般新闻催化"
    return "无明显新闻催化"


def _has_major_word(item: dict[str, Any]) -> bool:
    text = f"{item.get('title', '')} {item.get('content', '')}"
    return any(word.lower() in text.lower() for word in MAJOR_WORDS)


def _stock_news_reason(level: str, direct: bool, sector: str, sentiment: str) -> str:
    if sentiment == "negative":
        return "出现直接或板块相关新闻风险，盘中优先观察承接和资金回避。"
    if direct:
        return f"新闻中直接出现公司名称/代码，并与{sector}催化共振。"
    return f"未见公司直接新闻，但{sector}板块新闻热度靠前，属于板块映射催化。"


def _compact_news(item: dict[str, Any], sentiment: str, score: float, matched_keywords: list[str]) -> dict[str, Any]:
    return {
        "time": str(item.get("time", ""))[:19],
        "source": str(item.get("source", "")),
        "title": str(item.get("title", ""))[:120],
        "sentiment": sentiment,
        "score": round(float(score), 2),
        "matched_keywords": matched_keywords[:8],
        "url": str(item.get("url", "")),
    }


def _empty_news_analysis(reason: str) -> dict[str, Any]:
    return {
        "items_count": 0,
        "sector_heat": [],
        "stock_benefits": [],
        "top_news": [],
        "source": "news_disabled",
        "warnings": [reason],
    }
