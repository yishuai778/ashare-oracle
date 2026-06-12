# A股智能预警系统 v1

这是一个“盘前日报生成器”。它不会自动买卖股票，也不会连接券商接口，只负责在本地生成一份盘前研究报告，帮助你看：

- 外盘情绪
- 国内外新闻催化：哪些板块新闻最多、哪些票有直接/映射重大利好
- 今日可能的主攻板块
- 候选股票评分
- 每个热门板块里的龙1、龙2、龙3排序
- 量化资金参与痕迹
- 分时万手哥冲刺信号
- S1/S2 支撑位、R1/R2 压力位
- 你的做T纪律：水下 4%-5% 低吸、前高/压力位高抛、手续费约束

## 1. 最简单启动

进入项目目录：

```bash
cd /Users/yi/ai_investment
```

直接运行：

```bash
python3 -m ashare_alert daily --date 2026-06-12 --config config/settings.toml
```

运行成功后会看到类似：

```text
Markdown: reports/2026-06-12.md
HTML: reports/2026-06-12.html
Run JSON: runs/2026-06-12.json
```

然后打开：

- `reports/2026-06-12.md`：Markdown 日报
- `reports/2026-06-12.html`：浏览器可看的 HTML 日报
- `runs/2026-06-12.json`：本次运行的结构化数据，后面做回测用

如果不写日期，就用当天日期：

```bash
python3 -m ashare_alert daily
```

当前选股逻辑是：

1. 先找 4 个热门板块。
2. 每个热门板块里找最多 5 只热门股票。
3. 在每个板块内部按热度、换手、量比、成交额、技术结构、分时信号排序。
4. 输出龙1、龙2、龙3，以及每只股票的推荐理由。
5. 对每个板块的龙1/龙2额外抓腾讯和新浪分笔，生成盘中买卖建议。
6. 抓取国内外快讯和个股新闻，统计新闻命中最多的板块，并标出重大利好个股。

## 2. 当前为什么能直接跑

现在项目里已经放了样例数据：

```text
data/samples/market_hotspots.csv
data/samples/daily_history.csv
data/samples/tick_sample.csv
data/samples/news_sample.csv
```

所以就算你还没安装 `akshare`、`yfinance`，也能先生成完整报告。

报告里如果出现：

```text
AkShare unavailable, using sample market data
YFinance unavailable, using neutral fallback
openai API key not configured; using rule-based oracle
```

意思是：真实数据或 AI key 暂时没接上，系统自动降级到了样例数据和规则推演，不是程序坏了。

如果分时接口没拿到，报告会显示：

```text
逐笔/分时源：sample_tick_data
```

如果拿到真实分时，报告会显示：

```text
逐笔/分时源：akshare_intraday
```

分时分析会尝试识别：

- 固定时间间隔、固定手数的量化/TWAP/VWAP 痕迹
- 竞价、10点前、10:00-10:30、午后盘、尾盘集合竞价的阶段承接
- 单分钟放量拉升、放量回落和阶段净买卖压力
- 单笔万手级别成交作为辅助信号，不单独决定买卖建议
- 龙1/龙2的分笔买卖建议

当前龙1/龙2分笔分析采用：

```text
主源：腾讯历史分笔 stock_zh_a_tick_tx_js
校验：新浪分笔 stock_intraday_sina
```

腾讯成交量按“手”处理；新浪成交量按“股”转成“手”，并做去重。两个来源都失败时，报告会明确显示真实分笔不可用，不会用样例数据冒充实盘分笔。

新闻催化模块会尝试抓取：

```text
财联社电报 stock_info_global_cls
东方财富全球财经快讯 stock_info_global_em
富途全球快讯 stock_info_global_futu
新浪7x24 stock_info_global_sina
同花顺财经直播 stock_info_global_ths
央视新闻联播 news_cctv
东方财富个股新闻 stock_news_em
```

报告会统计“新闻命中最多板块”，并把直接出现公司名称/代码的新闻标成直接利好；如果没有直接个股新闻，但板块政策或海外映射很强，会标成板块映射利好。新闻源失败时使用 `data/samples/news_sample.csv`，并在数据质量里说明。

## 3. 安装真实数据依赖

项目用 `pyproject.toml` 管理依赖。推荐用 `uv`：

```bash
cd /Users/yi/ai_investment
uv sync
```

如果不用 `uv`，也可以用 pip：

```bash
python3 -m pip install pandas akshare yfinance openai jinja2 requests pytest
```

装完后再跑：

```bash
python3 -m ashare_alert daily
```

系统会优先尝试真实数据，失败时继续降级样例数据。

## 4. 配置文件

默认配置样例在：

```text
config/settings.example.toml
```

你可以复制一份正式配置：

```bash
cp config/settings.example.toml config/settings.toml
```

常用配置项：

```toml
[run]
candidate_limit = 40
report_dir = "reports"
run_dir = "runs"

[news]
enabled = true
max_items = 120
max_stock_news_per_code = 20
major_benefit_threshold = 8.0

[strategy]
deep_water_buy_pct = 4.0
deep_water_strict_pct = 5.0
take_profit_pct = 2.0
max_take_profit_pct = 3.0

[fees]
commission_rate = 0.00025
min_commission = 5.0
stamp_tax_rate = 0.0005
slippage_rate = 0.0005
```

如果你想把“水下 4%-5%”改成更严格，比如水下 5%-6%，改这里：

```toml
[strategy]
deep_water_buy_pct = 5.0
deep_water_strict_pct = 6.0
```

## 5. 自选股怎么改

自选股文件是：

```text
config/watchlist.csv
```

格式：

```csv
code,name,sector,note,familiar_low_pct
001896,豫能控股,电力,熟悉股性；关注水下4%-5%承接和60日线,4.0
002085,万丰奥威,低空经济,趋势容量活跃；接近前高注意高抛,4.0
```

你以后想重点盯某只票，就加一行。

字段说明：

- `code`：股票代码
- `name`：股票名
- `sector`：题材/板块
- `note`：你的主观心得，比如“水下四个点有承接”“前高容易抛压”
- `familiar_low_pct`：你熟悉的低吸区间

## 6. AI 推演怎么接

先复制环境变量样例：

```bash
cp .env.example .env
```

然后填：

```text
OPENAI_API_KEY=你的key
DEEPSEEK_API_KEY=你的key
WECHAT_WEBHOOK_URL=先不用填
```

当前 v1 里：

- 有 API key：尝试调用 LLM 做题材推演
- 没有 API key：自动使用规则模板

所以没 key 也能跑。

## 7. 测试

运行单元测试：

```bash
python3 -m unittest discover -s tests
```

当前应输出：

```text
Ran 6 tests
OK
```

## 8. 项目结构

```text
ashare_alert/
  __main__.py      # CLI 入口
  pipeline.py      # 每日生成流程
  data.py          # AkShare/YFinance/样例数据加载
  screener.py      # 龙头评分、做T纪律、候选筛选
  indicators.py    # 枢轴点、RSI、VWAP
  quant.py         # 量化痕迹识别
  llm.py           # OpenAI/DeepSeek 推演，失败自动降级
  report.py        # Markdown/HTML 报告渲染

config/
  settings.example.toml
  watchlist.csv

data/samples/
  market_hotspots.csv
  daily_history.csv
  tick_sample.csv

reports/
  生成的日报

runs/
  每次运行的 JSON 留痕
```

## 9. 注意

这个系统只做研究辅助，不做自动交易，不接券商下单接口。

报告里的“低吸”“高抛”“支撑”“压力”都是根据数据和规则算出来的提示，不是确定性结论。真正操作时仍然要看开盘承接、板块龙头状态、量能、盘口和风险。
