from __future__ import annotations

from html import escape
from pathlib import Path
import re
from typing import Any


def render_markdown(result: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# A股盘前智能预警日报 - {result['date']}")
    lines.append("")
    lines.append("> 研究辅助报告，不包含自动下单、撤单或任何券商交易接口。")
    lines.append("")
    lines.append(f"> {_data_quality_notice(result)}")
    lines.append("")
    lines.append("## 数据模式")
    sources = result.get("data_sources", {})
    lines.append(f"- 外盘数据源：{sources.get('global_markets', 'unknown')}")
    lines.append(f"- 热门板块源：{sources.get('sectors', 'unknown')}")
    lines.append(f"- 候选股行情源：{sources.get('candidates', 'unknown')}")
    lines.append(f"- 全市场快照源：{sources.get('market_snapshot', 'unknown')}")
    lines.append(f"- 日线历史源：{sources.get('history', 'unknown')}")
    lines.append(f"- 逐笔/分时源：{sources.get('ticks', 'unknown')}")
    lines.append(f"- 龙1/龙2双源分笔源：{sources.get('leader_ticks', 'unknown')}")
    lines.append(f"- 国内外新闻源：{sources.get('news', 'unknown')}")
    lines.append("")
    lines.append("## 全球情绪简报")
    for market in result["global_markets"]:
        lines.append(f"- {market['name']}({market['symbol']}): {market['change_pct']}% - {market.get('note', '')}")
    lines.append(f"- 今日大势推演：{result['oracle'].get('market_view', '暂无')}")
    lines.append("")
    lines.append("## 国内外新闻催化")
    news = result.get("news", {})
    lines.append(f"- 新闻样本数：{news.get('items_count', 0)}，来源：{news.get('source', sources.get('news', 'unknown'))}")
    sector_heat = news.get("sector_heat", [])
    if sector_heat:
        lines.append(f"- 新闻命中最多板块：{_format_news_sector_heat(sector_heat)}")
    else:
        lines.append("- 新闻命中最多板块：暂无可用新闻命中。")
    stock_benefits = news.get("stock_benefits", [])
    if stock_benefits:
        lines.append(f"- 重大利好个股：{_format_stock_benefits(stock_benefits)}")
    else:
        lines.append("- 重大利好个股：暂无直接或板块映射重大利好。")
    top_news = news.get("top_news", [])
    if top_news:
        lines.append(f"- 重点新闻：{_format_news_items(top_news[:5])}")
    lines.append("")
    lines.append("## 今日4个热门板块")
    for sector in result.get("sectors", []):
        heat = sector.get("news_heat", {})
        heat_text = ""
        if heat:
            heat_text = f" 新闻命中 {heat.get('news_count', 0)} 条，正向 {heat.get('positive_count', 0)} 条。"
        lines.append(
            f"- **{sector.get('rank')}. {sector.get('name')}（{sector.get('type', '')}）**："
            f"{sector.get('reason', '')} 热度分 {sector.get('heat_score', 0)}。{heat_text}"
        )
    lines.append("")
    lines.append("## 板块内龙头股票池")
    for sector in result.get("sectors", []):
        lines.append(f"### {sector.get('rank')}. {sector.get('name')}：板块内5只热门股")
        lines.append(f"- 板块推荐理由：{sector.get('reason', '')}")
        if sector.get("news_heat"):
            lines.append(f"- 新闻催化：{_format_sector_news_detail(sector.get('news_heat', {}))}")
        if not sector.get("stocks"):
            lines.append("- 未获取到可用成分股，等待数据源恢复。")
            lines.append("")
            continue
        for item in sector["stocks"]:
            q = item["quant"]
            d = item["discipline"]
            p = item["pivot"]
            lines.append(f"- **{item['dragon_rank']}｜{item['code']} - {item['name']}**")
            lines.append(f"  - 推荐理由：{'；'.join(item.get('recommendation_reasons', []))}")
            if item.get("news_benefit"):
                lines.append(f"  - 新闻利好：{_format_stock_benefit_detail(item.get('news_benefit', {}))}")
            lines.append(f"  - 龙头评级：{item['rating']}，综合评分 {item['score']}/100")
            lines.append(f"  - 价格状态：收盘 {item['price']}，涨跌幅 {item['change_pct']}%，换手 {item['turnover_rate']}%，RSI {item['rsi']}，VWAP近似 {item['vwap']}")
            lines.append(f"  - 分时/量化：**{q['level']}**。{q['reason']}；{'；'.join(q.get('signals', []))}")
            lines.append(f"  - 技术位：P={p['pivot']:.2f}，S1={p['s1']:.2f}，S2={p['s2']:.2f}，R1={p['r1']:.2f}，R2={p['r2']:.2f}，近端前高={item['prev_high']:.2f}")
            lines.append(f"  - 做T纪律：{d['buy_text']} {d['sell_text']} {d['cost_text']}")
            lines.append(f"  - 风险提示：{'；'.join(item['risks'])}")
            if item.get("note"):
                lines.append(f"  - 自选备注：{item['note']}")
        lines.append("")
    lines.append("## 龙1/龙2分笔买卖建议")
    for sector in result.get("sectors", []):
        leaders = [item for item in sector.get("stocks", []) if item.get("dragon_rank") in {"龙1", "龙2"}]
        if not leaders:
            continue
        lines.append(f"### {sector.get('rank')}. {sector.get('name')}")
        for item in leaders:
            advice = item.get("tick_advice") or {}
            lines.append(f"- **{item.get('dragon_rank')}｜{item['code']} - {item['name']}**")
            lines.append(f"  - 数据源状态：腾讯={advice.get('source_status', {}).get('tencent', 'not_requested')}；新浪={advice.get('source_status', {}).get('sina', 'not_requested')}；主分析源={advice.get('primary_source', 'none')}")
            lines.append(f"  - 分笔规模：腾讯 {advice.get('tencent_rows', 0)} 行；新浪 {advice.get('sina_rows', 0)} 行")
            lines.append(f"  - 阶段分时：{_format_phase_analysis(advice.get('phase_analysis', []))}")
            lines.append(f"  - 核心大单：{_format_big_orders(advice.get('big_orders', []))}")
            lines.append(f"  - 放量冲刺：{_format_minutes(advice.get('sprint_minutes', []))}")
            lines.append(f"  - 放量回落：{_format_minutes(advice.get('risk_minutes', []))}")
            lines.append(f"  - 量化痕迹：{'；'.join(advice.get('quant_notes', [])) or '暂无'}")
            lines.append(f"  - 分笔结论：{advice.get('conclusion', '暂无真实分笔结论')}")
            lines.append(f"  - 当日买卖建议：{advice.get('trade_advice', '暂无分笔建议')}")
        lines.append("")
    lines.append("## 数据质量与降级说明")
    if result["warnings"]:
        for warning in result["warnings"]:
            lines.append(f"- {warning}")
    else:
        lines.append("- 数据链路未发现降级。")
    lines.append("")
    lines.append("## 风控底线")
    lines.append("- 未到支撑位、无承接、龙头破板或板块小弟不跟时，只观察，不追高。")
    lines.append("- 做T收益必须扣除手续费、印花税和滑点后再判断是否值得执行。")
    return "\n".join(lines) + "\n"


def _format_big_orders(items: list[dict[str, Any]]) -> str:
    if not items:
        return "未发现>=10000手大单"
    parts = []
    for item in items[:5]:
        amount_wan = int(item.get("amount", 0) / 10000)
        parts.append(
            f"{item.get('time')} {item.get('price')}元 {item.get('volume_hands')}手 {item.get('side')} 约{amount_wan}万"
        )
    return "；".join(parts)


def _format_minutes(items: list[dict[str, Any]]) -> str:
    if not items:
        return "未触发"
    parts = []
    for item in items[:5]:
        parts.append(
            f"{item.get('minute')} {item.get('open')}->{item.get('close')} 涨跌{item.get('pct')}% 量能{item.get('volume_x')}倍"
        )
    return "；".join(parts)


def _format_phase_analysis(items: list[dict[str, Any]]) -> str:
    if not items:
        return "无真实分时阶段数据"
    parts = []
    for item in items:
        name = item.get("name", "未知阶段")
        if not item.get("available"):
            parts.append(f"{name}：无数据")
            continue
        parts.append(
            f"{name}：{item.get('open')}->{item.get('close')}，涨跌{item.get('pct')}%，"
            f"量能{item.get('volume_x')}倍，净买{item.get('net_volume_hands')}手，"
            f"{item.get('assessment', '')}"
        )
    return "；".join(parts)


def _format_news_sector_heat(items: list[dict[str, Any]]) -> str:
    parts = []
    for item in items[:4]:
        parts.append(
            f"{item.get('sector')} {item.get('news_count', 0)}条/正向{item.get('positive_count', 0)}条/分{item.get('score', 0)}"
        )
    return "；".join(parts)


def _format_stock_benefits(items: list[dict[str, Any]]) -> str:
    parts = []
    for item in items[:8]:
        rank = item.get("dragon_rank", "")
        prefix = f"{rank}｜" if rank else ""
        parts.append(f"{prefix}{item.get('code')} {item.get('name')}：{item.get('level')}，分{item.get('score')}")
    return "；".join(parts)


def _format_news_items(items: list[dict[str, Any]]) -> str:
    parts = []
    for item in items:
        source = str(item.get("source", ""))
        title = str(item.get("title", ""))
        url = str(item.get("url", "")).strip()
        if url.startswith(("http://", "https://")):
            parts.append(f"{source}[《{title}》]({url})")
        else:
            parts.append(f"{source}《{title}》(无链接)")
    return "；".join(parts)


def _format_sector_news_detail(item: dict[str, Any]) -> str:
    text = f"新闻命中 {item.get('news_count', 0)} 条，正向 {item.get('positive_count', 0)} 条，风险 {item.get('risk_count', 0)} 条。"
    top = item.get("top_news", [])
    if top:
        text += f" 代表新闻：{_format_news_items(top[:2])}"
    return text


def _format_stock_benefit_detail(item: dict[str, Any]) -> str:
    text = f"{item.get('level')}（新闻分 {item.get('score')}）：{item.get('reason', '')}"
    matched = item.get("matched_news", [])
    if matched:
        text += f" 依据：{_format_news_items(matched[:2])}"
    return text


def _uses_sample_data(result: dict[str, Any]) -> bool:
    sources = result.get("data_sources", {})
    return any("sample" in str(value) or "fallback" in str(value) for value in sources.values())


def _data_quality_notice(result: dict[str, Any]) -> str:
    sources = result.get("data_sources", {})
    candidates = str(sources.get("candidates", "unknown"))
    history = str(sources.get("history", "unknown"))
    ticks = str(sources.get("ticks", "unknown"))
    if "sample" in candidates or "fallback" in candidates:
        return "⚠️ 当前候选股价格使用样例/降级数据，不是实时行情；价格和技术位只用于演示系统流程。"
    if "sample" in history or "fallback" in history:
        return "⚠️ 当前候选股价格来自真实行情，但部分技术位使用样例/降级日线补齐，需核对后再用于实盘。"
    if "sample" in ticks or "fallback" in ticks:
        return "⚠️ 当前候选股价格和日线技术位来自真实行情；逐笔/分时量化痕迹仍使用样例或缺失数据，仅供演示。"
    return "当前报告优先使用真实行情源生成。"


def render_html(result: dict[str, Any], markdown: str) -> str:
    body = _markdown_to_html(markdown)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>A股盘前智能预警日报 - {escape(result['date'])}</title>
  <style>
    body {{ margin: 0; background: #f4f6f8; color: #17202a; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; line-height: 1.72; }}
    main {{ max-width: 980px; margin: 28px auto; padding: 34px 42px; background: #fff; border: 1px solid #d8dee6; box-shadow: 0 18px 50px rgba(23,32,42,.08); }}
    h1, h2, h3 {{ line-height: 1.35; }}
    h1 {{ margin-top: 0; font-size: 30px; }}
    h2 {{ margin-top: 32px; padding-top: 20px; border-top: 1px solid #d8dee6; font-size: 22px; }}
    h3 {{ margin-top: 24px; font-size: 18px; }}
    blockquote {{ margin: 16px 0; padding: 12px 14px; border-left: 4px solid #b3261e; background: #fff1ef; color: #4a5563; }}
    ul {{ padding-left: 22px; }}
    li {{ margin: 6px 0; }}
    strong {{ color: #b3261e; }}
    @media (max-width: 760px) {{ main {{ margin: 0; padding: 22px; }} }}
  </style>
</head>
<body>
  <main class="md">{body}</main>
</body>
</html>
"""


def _inline_markdown(text: str) -> str:
    link_placeholders: list[str] = []

    def replace_link(match: re.Match[str]) -> str:
        label = escape(match.group(1))
        url = escape(match.group(2), quote=True)
        placeholder = f"@@LINK{len(link_placeholders)}@@"
        link_placeholders.append(f'<a href="{url}" target="_blank" rel="noopener noreferrer">{label}</a>')
        return placeholder

    text_with_links = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", replace_link, text)
    escaped = escape(text_with_links)
    parts = escaped.split("**")
    if len(parts) == 1:
        output_text = escaped
    else:
        output = []
        for idx, part in enumerate(parts):
            if idx % 2 == 1:
                output.append(f"<strong>{part}</strong>")
            else:
                output.append(part)
        output_text = "".join(output)
    for idx, link in enumerate(link_placeholders):
        output_text = output_text.replace(f"@@LINK{idx}@@", link)
    return output_text


def _markdown_to_html(markdown: str) -> str:
    lines = markdown.splitlines()
    html: list[str] = []
    in_list = False
    for line in lines:
        if not line.strip():
            if in_list:
                html.append("</ul>")
                in_list = False
            continue
        if line.startswith("- ") or line.startswith("  - "):
            if not in_list:
                html.append("<ul>")
                in_list = True
            html.append(f"<li>{_inline_markdown(line.strip()[2:])}</li>")
            continue
        if in_list:
            html.append("</ul>")
            in_list = False
        if line.startswith("# "):
            html.append(f"<h1>{_inline_markdown(line[2:])}</h1>")
        elif line.startswith("## "):
            html.append(f"<h2>{_inline_markdown(line[3:])}</h2>")
        elif line.startswith("### "):
            html.append(f"<h3>{_inline_markdown(line[4:])}</h3>")
        elif line.startswith("> "):
            html.append(f"<blockquote>{_inline_markdown(line[2:])}</blockquote>")
        else:
            html.append(f"<p>{_inline_markdown(line)}</p>")
    if in_list:
        html.append("</ul>")
    return "\n".join(html)


def write_reports(result: dict[str, Any], report_dir: str) -> tuple[Path, Path]:
    directory = Path(report_dir)
    directory.mkdir(parents=True, exist_ok=True)
    markdown = render_markdown(result)
    html = render_html(result, markdown)
    md_path = directory / f"{result['date']}.md"
    html_path = directory / f"{result['date']}.html"
    md_path.write_text(markdown, encoding="utf-8")
    html_path.write_text(html, encoding="utf-8")
    return md_path, html_path
