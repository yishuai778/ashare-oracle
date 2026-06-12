from __future__ import annotations

from datetime import date
import json
import math
from pathlib import Path
from typing import Any

from .config import Settings, ensure_runtime_dirs
from .data import fetch_leader_tick_sources, load_data, prepare_default_files
from .llm import infer_sectors
from .news import attach_news_to_report, collect_and_analyze_news
from .quant import analyze_tick_advice
from .report import write_reports
from .screener import analyze_candidates


def _build_sector_groups(hot_sectors: list[dict[str, Any]], analyzed: list[dict[str, Any]], stocks_per_sector: int) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for sector in hot_sectors:
        name = sector["name"]
        stocks = [item for item in analyzed if item.get("sector") == name]
        stocks = sorted(stocks, key=lambda x: x["score"], reverse=True)[:stocks_per_sector]
        for idx, item in enumerate(stocks, start=1):
            item["dragon_rank"] = f"龙{idx}" if idx <= 3 else f"跟风{idx}"
            item["rating"] = f"{item['dragon_rank']} / {item['rating']}"
        groups.append(
            {
                **sector,
                "stocks": stocks,
                "reason": sector.get("reason") or "板块热度靠前，需结合开盘承接验证。",
            }
        )
    return groups


def _leader_codes_for_tick_advice(sector_groups: list[dict[str, Any]]) -> list[str]:
    codes: list[str] = []
    for sector in sector_groups:
        for stock in sector.get("stocks", []):
            if stock.get("dragon_rank") in {"龙1", "龙2"}:
                codes.append(str(stock["code"]).zfill(6))
    return list(dict.fromkeys(codes))


def _attach_tick_advice(sector_groups: list[dict[str, Any]], tick_sources: dict[str, dict[str, Any]]) -> None:
    for sector in sector_groups:
        for stock in sector.get("stocks", []):
            if stock.get("dragon_rank") in {"龙1", "龙2"}:
                stock["tick_advice"] = analyze_tick_advice(tick_sources.get(stock["code"]), stock)


def _leader_tick_source_label(tick_sources: dict[str, dict[str, Any]]) -> str:
    if not tick_sources:
        return "leader_tick_unavailable"
    total = len(tick_sources)
    ok = 0
    partial = 0
    for payload in tick_sources.values():
        status = payload.get("source_status", {})
        source_ok = [status.get("tencent") == "ok", status.get("sina") == "ok"]
        if all(source_ok):
            ok += 1
        elif any(source_ok):
            partial += 1
    if ok == total:
        return "akshare_tencent_sina"
    if ok or partial:
        return "akshare_tencent_sina_partial"
    return "leader_tick_unavailable"


def _json_clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _json_clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_clean(v) for v in value]
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def run_daily(report_date: str | None, settings: Settings) -> dict[str, Any]:
    report_date = report_date or date.today().isoformat()
    ensure_runtime_dirs(settings)
    prepare_default_files()

    bundle = load_data(settings, report_date)
    analyzed = analyze_candidates(bundle.candidates, bundle.history, bundle.ticks, settings, report_date)
    sector_groups = _build_sector_groups(bundle.hot_sectors, analyzed, settings.run.stocks_per_sector)
    leader_codes = _leader_codes_for_tick_advice(sector_groups)
    leader_tick_sources, leader_tick_warnings = fetch_leader_tick_sources(settings, leader_codes, report_date)
    _attach_tick_advice(sector_groups, leader_tick_sources)
    selected = [stock for sector in sector_groups for stock in sector["stocks"]]
    news_analysis, news_warnings, news_source = collect_and_analyze_news(settings, report_date, sector_groups, selected)
    attach_news_to_report(sector_groups, news_analysis)
    oracle = infer_sectors(bundle.global_markets, analyzed, settings, bundle.warnings)
    warnings = list(dict.fromkeys([*bundle.warnings, *leader_tick_warnings, *news_warnings, *oracle.get("warnings", [])]))
    data_sources = dict(bundle.data_sources)
    data_sources["leader_ticks"] = _leader_tick_source_label(leader_tick_sources)
    data_sources["news"] = news_source
    result: dict[str, Any] = {
        "date": report_date,
        "data_sources": data_sources,
        "global_markets": bundle.global_markets,
        "oracle": oracle,
        "news": news_analysis,
        "hot_sectors": bundle.hot_sectors,
        "sectors": sector_groups,
        "candidates_count": len(analyzed),
        "selected": selected,
        "warnings": warnings,
    }

    md_path, html_path = write_reports(result, settings.run.report_dir)
    result["outputs"] = {"markdown": str(md_path), "html": str(html_path)}
    run_path = Path(settings.run.run_dir) / f"{report_date}.json"
    result["outputs"]["run_json"] = str(run_path)
    result = _json_clean(result)
    run_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return result
