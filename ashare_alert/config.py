from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class RunSettings:
    candidate_limit: int = 40
    hot_sector_count: int = 4
    stocks_per_sector: int = 5
    report_dir: str = "reports"
    run_dir: str = "runs"
    sample_dir: str = "data/samples"
    allow_sample_fallback: bool = True


@dataclass(frozen=True)
class DataSettings:
    use_akshare: bool = True
    use_yfinance: bool = True
    watchlist_path: str = "config/watchlist.csv"
    market_sample_path: str = "data/samples/market_hotspots.csv"
    history_sample_path: str = "data/samples/daily_history.csv"
    tick_sample_path: str = "data/samples/tick_sample.csv"
    news_sample_path: str = "data/samples/news_sample.csv"


@dataclass(frozen=True)
class NewsSettings:
    enabled: bool = True
    max_items: int = 120
    max_stock_news_per_code: int = 20
    major_benefit_threshold: float = 8.0


@dataclass(frozen=True)
class StrategySettings:
    deep_water_buy_pct: float = 4.0
    deep_water_strict_pct: float = 5.0
    take_profit_pct: float = 2.0
    max_take_profit_pct: float = 3.0
    turnover_min_pct: float = 10.0
    turnover_max_pct: float = 30.0
    float_market_cap_min_bil: float = 60.0
    float_market_cap_max_bil: float = 400.0


@dataclass(frozen=True)
class FeeSettings:
    commission_rate: float = 0.00025
    min_commission: float = 5.0
    stamp_tax_rate: float = 0.0005
    slippage_rate: float = 0.0005


@dataclass(frozen=True)
class LLMSettings:
    provider: str = "openai"
    model: str = "gpt-4o-mini"
    enabled: bool = True
    timeout_seconds: int = 20


@dataclass(frozen=True)
class Settings:
    run: RunSettings = RunSettings()
    data: DataSettings = DataSettings()
    news: NewsSettings = NewsSettings()
    strategy: StrategySettings = StrategySettings()
    fees: FeeSettings = FeeSettings()
    llm: LLMSettings = LLMSettings()


def _section(data: dict, name: str) -> dict:
    value = data.get(name, {})
    return value if isinstance(value, dict) else {}


def load_settings(path: str | Path | None = None) -> Settings:
    config_path = Path(path or "config/settings.toml")
    if not config_path.exists():
        config_path = Path("config/settings.example.toml")
    raw: dict = {}
    if config_path.exists():
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))

    return Settings(
        run=RunSettings(**_section(raw, "run")),
        data=DataSettings(**_section(raw, "data")),
        news=NewsSettings(**_section(raw, "news")),
        strategy=StrategySettings(**_section(raw, "strategy")),
        fees=FeeSettings(**_section(raw, "fees")),
        llm=LLMSettings(**_section(raw, "llm")),
    )


def ensure_runtime_dirs(settings: Settings) -> None:
    Path(settings.run.report_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.run.run_dir).mkdir(parents=True, exist_ok=True)
