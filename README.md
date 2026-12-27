# HK IPO Monitor

**香港 IPO 市场月度研究工具 · Hong Kong IPO research toolkit**

[公开月报](#公开月报样例) · [数据验收](#数据质量检查示例) · [中文介绍](#中文介绍) · [English overview](#english) · [快速运行](#快速运行) · [MIT](LICENSE)

Track Hong Kong IPO proceeds, sponsor mandates and the AH premium from public filings. Follow the evidence from each listing to a monthly report and a source-linked workbook.

## 中文介绍

**HK IPO Monitor** 是面向股权资本市场（ECM）研究的开源工具，按月跟踪香港主板及 GEM 的新股发行、保荐机构市场份额和上市后表现。项目以单笔上市交易为分析单位，将发行条款、保荐人、认购情况与交易行情关联起来，支持从市场汇总数据追溯至发行人公告。

**v2.7 自动化范围**　程序采集上市清单、全口径保荐席位和 HSAHP，可选从配发结果核准发行条款，生成核心 IPO 宗数榜、逐单分摊金额和保荐人金额榜，按期冻结 SQLite 版本并自动比较差异。可选提取发行市值、定价区间、认购倍数和基石获配。可按上市月追踪前 20 个成交日，计算回报、破发率、换手率与相对恒指表现。可跟踪公开申请、重递候选、聆讯后资料集、月末在审及获批待上市存量和赴港备案。支持行业建议、行业募资及发行市值汇总和四类中介排名。可从已冻结批次生成[十表 Excel 底稿](hk-ipo-monitor/references/validation-v2.7.md)。行业归属、跨名称主体匹配及文件缺口仍需人工复核。[行业与中介验收](hk-ipo-monitor/references/validation-v2.6.md) · [配发验证](hk-ipo-monitor/references/validation-v2.1.md) · [历史版本验证](hk-ipo-monitor/references/validation-v2.2.md)

## 公开月报样例

**[下载 2025 年 3 月样例月报 · PDF](https://github.com/billyzly/hk-ipo-monitor/raw/refs/heads/main/examples/HK_IPO_Monitor_202503_Sample.pdf)**　·　[在线预览](examples/HK_IPO_Monitor_202503_Sample.pdf)　·　[English overview](#english)

这份 5 页历史回溯样例使用公开披露数据，涵盖月度概览、发行明细、保荐人排名、AH 股价差和数据验收。点击 PDF 第 2 页的发行人名称，可查看对应配发公告。

### PDF 月度概览

3 月核心 IPO 募资 96.68 亿港元，其中蜜雪集团、赤峰黄金和南山铝业国际合计占 89.2%。剔除规模最大的蜜雪集团后，余下五宗仍募资 62.13 亿港元，超过 1 月全月。

[![2025 年 3 月 PDF 月度概览，含各月募资额与前三大项目占比](examples/monthly-overview.png)](examples/HK_IPO_Monitor_202503_Sample.pdf)

### Excel 保荐人排行榜

一季度，华泰国际、高盛和瑞银各参与 3 宗上市，并列第一。瑞银参与的找钢集团属于 De-SPAC 交易，计入全口径项目数，不分摊核心 IPO 募资额。

![Excel 保荐人排名工作表，列示一季度 19 家机构的项目数、分摊募资额和金额份额](examples/sponsor-ranking.png)

## 数据采集与验收流程

```mermaid
flowchart TD
    A["确定报告月、截止日及统计窗口"] --> B["披露易 · 主板中英文及 GEM 新上市报告"]
    A --> C["港交所、证监会及恒生指数公司"]
    B --> D["匹配上市日与代码，核对保荐人和上市方式"]
    D --> E["核对招股章程、配发结果及更正公告"]
    D --> F["编制全口径保荐榜及核心 IPO 募资榜"]
    C --> G["核对上市申请、备案、交易行情及 HSAHP"]
    E --> H{"股数、金额、样本与出处是否一致？"}
    F --> H
    G --> H
    H -->|是| I["复核 PDF 与 Excel 并归档版本"]
    H -->|否| J["待核字段留空，列明差异并保留初版"]
    J --> K["查证迟发及更正公告"]
    K --> E
```

## 数据质量检查示例

| 检查项 | 2025 年第一季度样例 | 验收结果 |
| --- | --- | --- |
| 上市记录匹配 | 按上市日及五位股票代码比对主板中英文报告 | 17 条逐一匹配，GEM 无新增 |
| 样本分类 | 17 条记录剔除比优集团转板后，保留 16 宗有保荐人的项目。另剔除找钢集团 De-SPAC | 核心 IPO 共 15 宗 |
| 发行条款 | 逐笔比对发行价，并核对香港公开发售与国际发售的股数之和 | 15 宗发行价一致，股数差额均为 0 |
| 联席保荐分摊 | 15 宗核心 IPO 对应 23 个保荐席位，另有 3 个 De-SPAC 席位 | 发行人和保荐人两端均为 17,211,884,865 港元 |
| 外部总量对照 | [港交所一季度业绩第 7 页](https://www.hkex.com.hk/-/media/HKEX-Market/News/News-Release/2025/250430news/250430news_e.pdf#page=7)列示 IPO 募资 187 亿港元，本样例绿鞋前合计 172.12 亿港元 | 分列两种口径，差额尚未逐项归因 |

**复现一次股数检查。** [蜜雪集团配发公告第 3 页](https://www1.hkexnews.hk/listedco/listconews/sehk/2025/0228/2025022801728_c.pdf#page=3)披露，香港公开发售 8,530,000 股，国际发售 8,529,900 股。两者合计 17,059,900 股，按发行价 202.50 港元计算，募资 3,454,629,750 港元。

以下用简化的模拟摘要测试核验逻辑。把国际发售量增加 1 股后，应转入人工复核。

```bash
PYTHONPATH=hk-ipo-monitor/scripts python3 - <<'PY'
from offer_parser import parse

summary = '''股份代號 123
開始買賣日期 2025年12月1日
最終發售價 2.50 港元
發售股份及股本
發售股份數目（於超額配股權獲行使前） 1,000,000
香港公開發售的最終發售股份數目 100,000
國際發售的最終發售股份數目 900,000'''
def status(text):
    return parse(text, "00123", "2025-12-01", "2.50")["status"]

assert status(summary) == "VERIFIED"
assert status(summary.replace("900,000", "900,001")) == "REVIEW_REQUIRED"
PY
```

更多边界测试见[测试用例](tests/test_offers.py)。

## 研究范围

| 研究主题 | 主要指标与分析方法 |
| --- | --- |
| 发行规模与行业结构 | 对比当年与前三年同期的累计募资额，按行业拆分上市家数、募资额和发行市值。剔除当月最大一宗 IPO 后重新计算募资增速，衡量大型项目对市场增长的贡献。 |
| 上市申请与项目储备 | 跟踪月末在审及获批待上市企业数量，分别记录首次递表、重新递表、通过聆讯和境外上市备案等事件。 |
| 发行定价与投资者需求 | 分析最终发行价在招股区间内的相对位置、基石投资者实际获配比例，以及香港公开发售和国际配售的认购倍数。 |
| 保荐人与中介机构 | 按项目数量和分摊募资额衡量保荐人的市场份额，统计会计师、发行人法律顾问及行业顾问的项目覆盖情况。 |
| 上市后表现 | 以发行价为基准，计算上市首日、第 5 和第 20 个交易日的回报率及破发比例，分别披露各观察期的有效样本数。 |
| AH 股估值差异 | 跟踪恒生沪深港通 AH 股溢价指数（HSAHP）的月末收盘点位、同比及环比变动、距年内高低点的幅度，以及 H 股相对 A 股的隐含折价率。 |

### 核心统计口径

**IPO 募资额**按上市日归入报告期，逐笔以最终发行价乘以发售量调整后的发售股数，不含行使超额配股权涉及的股份。月度和年初至今的募资总额均以港元汇总。

**保荐人排名**区分核心 IPO 与全口径上市项目。核心 IPO 榜反映募资项目的市场份额。全口径榜另计有保荐人参与的介绍上市、预托证券上市及 De-SPAC 交易，列示近 24 个月、近 12 个月及年初至今的项目数。

例如，一宗募资 30 亿港元的 IPO 由三家机构联席保荐。该项目在市场总量中计为 1 宗，募资额为 30 亿港元。三家机构在项目榜中各计 1 宗，在金额榜中各计 10 亿港元。因此，保荐项目数之和可以高于上市家数，分摊后的募资额之和应与市场募资总额一致。

### 数据来源与研究交付

项目以[披露易](https://www.hkexnews.hk/)的新上市报告、招股章程及配发结果为基础，结合[港交所](https://www.hkex.com.hk/)市场统计与交易日报、[中国证监会](https://www.csrc.gov.cn/)境外上市备案信息及[恒生指数公司](https://www.hsi.com.hk/eng/indexes/all-indexes/ahpremium)的指数数据进行核对。

- **独立运行 Python 脚本**可生成上市明细、保荐人榜单、指数日收盘序列、待核清单及含可重算公式和两类趋势图的 Excel 底稿。
- **配合研究代理**可逐笔复核发行文件和更正公告，编制中文 PDF 月报及附原文链接和计算公式的 Excel 底稿。尚未披露或存在冲突的数据保留空值，注明缺口，并在后续版本中记录修订。

[使用说明](hk-ipo-monitor/SKILL.md) · [数据口径](hk-ipo-monitor/references/method.md) · [报告结构与验收](hk-ipo-monitor/references/report.md)

## 快速运行

v2.7 使用 Python 3.10+ 标准库、SQLite 和 curl。解析配发公告与招股书需要 Poppler 的 `pdftotext`。从仓库根目录执行下面的命令。独立安装时可用 `python3 hk-ipo-monitor/scripts/monitor.py` 代替 `python3 -m hkipo`。

```bash
python3 -m unittest discover -s tests -b
python3 -m hkipo init
M=2026-11
OUT="runs/$M-$(date +%s)"
python3 -m hkipo update --month "$M" --out "$OUT"
```

首次运行无需底稿。程序在当前工作目录创建 `.hkipo/monitor.sqlite3`，保存原始年表、指数文件、上市记录、保荐席位和审核结果。采集及历史查询命令可用 `--db` 指向同一数据库。未指定 `--out` 时自动新建时间戳目录。月中可指定 `--as-of YYYY-MM-DD`，当月默认截到运行当天。该参数过滤事件日期，不能还原历史披露时点。

| 退出码 | 状态 | 如何处理 |
|---|---|---|
| 0 | SUCCESS | 采集范围内核对通过，可继续编报 |
| 1 | 参数错误 | 检查路径、日期与参数 |
| 2 | PARTIAL | 查看缺口，允许复核及初版 |
| 3 | SOURCE_FAILED | 核心下载失败，核实来源再重跑 |
| 4 | VALIDATION_FAILED | 文件、价格、主体或勾稽异常，暂停发布 |
| 5 | SCHEMA_CHANGED | 年份或表头异常，更新映射后重跑 |

空库通常返回 2。调度器应保留该状态。脚本会动态查找主板中英文和 GEM 年表，无法发现时尝试已有地址。下载失败会重试，单文件默认上限 64 MiB，可通过 `--max-bytes` 调整。中英文主板按上市日和代码核对，GEM 合并双行表头。例外依据在 [corrections.json](hk-ipo-monitor/references/corrections.json) 中。

| 输出 | 内容 |
|---|---|
| manifest.json | 运行编号、退出码、问题、来源、覆盖日期及统计值 |
| listings.csv / excluded.csv | 发行明细和被排除或待判断的记录 |
| sponsors.csv / sponsor_rank_all_mandates.csv | 保荐人明细和全口径席位榜，后者替代 rank.csv |
| hsahp.csv | 指数日收盘序列 |
| review.csv | 尚缺发售股数的记录，供复核后导入 |
| changes.json / changes.md | 逐项变动、基准运行编号及同名来源的内容变化 |
| raw/ | 本次运行原件和哈希清单 |

`stats` 中的 `core` 为已发现的核心项目数。目标年度覆盖不足时，`hkd` 留空，`verified_subtotal_hkd` 仅合计已有审核依据的项目。GEM 表头日期可能停留在最后一宗交易日。日期早于观察日会触发复核，不能据此断言漏报或将空白期计为零。历史窗口的缺口单列，检查滚动排名时须查看 `unconfirmed_years` 和 `sources`。

### 核准配发与复算

```bash
D=hk-ipo-monitor/scripts
python3 -m hkipo update --month "$M" --allotments month --out "$OUT-offers"
python3 "$D/check.py" "$OUT-offers"
```

`--allotments month` 查当月缺失的股数，`--allotments ytd` 查年内缺口。省略时沿用基础采集流程。系统先查中文公告索引，必要时逐日回查此前一周的工作日。只处理上市前 14 天至挂牌日、代码匹配的配发公告。索引缺项或多份匹配转人工，不会自动跟踪所有更正公告。已入库股数按上市日、代码及发行价复用，定期核对更正公告。

- 如已有下载原件，可用 `--documents PATH` 并按 `五位代码-原PDF文件名` 保存，例如 `09917-2026110901212_c.pdf`。只使用可信且保留原文件名的披露易原件，程序按交易板块及文件名推定本地文件的官方链接。
- `--offline --cache PATH` 同时禁用年表和配发联网。需复用年表、在线补查配发时加 `--fetch-pdfs`。兼容入口 `python3 "$D/allotments.py" "$OUT" --out "$OUT-offers"` 默认沿用年表并联网查 PDF，结果写入新目录。使用自定义数据库时传入相同的 `--db`。
- 原生文本按版面保留行和页，扫描全文查找中英文发售摘要。校验代码、交易日期、港元发行价、股份单位、分配及超额配售口径。单列的优先发售只在国际份额明确排除该项时加回。可识别的同口径总额按披露精度核对。仅披露初始量时，须有两项最终分配、相符的初始量和总额旁证。
- 缺少可用摘要时，尝试识别少文字页面。OCR 需另装 Poppler 的 pdftoppm 和 Tesseract，建议安装 chi_tra 与 eng 语言包。可用 `--ocr chi_tra+eng` 指定语言或 `--ocr off` 关闭。OCR 结果一律保留人工复核。
- `candidates.csv` 按项目列出核准、待核或失败状态。`allotments.json` 另存原文标签、链接、页码和失败原因，`allotment_errors.json` 单列失败项。通过核对且运行无严重错误时，程序将已核数据和证据哈希写入 SQLite。只有股数缺口的项目出现在 `review.csv`，请按目标期间筛选。
- 历史年表失效时，程序仍可输出目标年 PDF 诊断。退出码 3–5 的运行不写入可复用的自动核准记录，滚动榜暂停引用。

**保荐人榜单**　`sponsor_rank_core_ipo.csv` 给出核心宗数，`sponsor_rank_allocated_proceeds.csv` 给出联席均分金额与份额，均含 month 和 ytd。`sponsor_deal_allocation.csv` 保存年内逐笔明细。排名用未舍入的分数计算，同额并列。金额精确到百万分之一港元并按名称顺序分配尾差，份额以最大余数法保留十二位小数。分摊金额不代表实际收费。样本内占比为 `verified_share`，仅在覆盖完整时填写 `market_share`。全口径席位榜始终独立。

**人工复核**　对照公告及更正文件，在 `review.csv` 的副本填入绿鞋前 `units`、披露易链接 `allotment_url`，将已核行的 `status` 改为 `VERIFIED`。保存为 reviewed.csv，保留五位代码、日期和发行价。

```bash
python3 -m hkipo import-csv --file reviewed.csv
python3 -m hkipo update --month "$M" --offline --cache "$OUT/raw" --out "$OUT-reviewed"
python3 "$D/check.py" "$OUT-reviewed"
```

已有核准 Excel 可改用 `python3 -m hkipo import-excel --file verified.xlsx`，或在采集时加 `--prior verified.xlsx`。按表头识别上市日、代码、发行价、发售单位数和公告链接，兼容同页多表及旧版 W、AK、K 列布局。导入只信任使用者已复核的输入，程序检查链接和匹配键，不能替代公告原文审核。重复导入相同数量会复用，数量冲突时整批回滚。如须更正已有股数，用已核 CSV 增加 previous_units 和 reason 两列，填写旧股数和原因。运行 `python3 -m hkipo amend-csv --file corrected.csv` 追加更正，再重新采集。仅适用于上市日、代码、价格不变的股数更正。同批有旧值不符、重复行、未审核行或无实际更改时整批回滚。

### 认购、定价与基石获配

```bash
python3 -m hkipo update --month 2026-11 --research month --out runs/nov-research
python3 hk-ipo-monitor/scripts/check.py runs/nov-research
```

`--research month` 检查当月核心 IPO，`--research ytd` 覆盖年内。该选项包含配发核查并重读已有股数的公告，旧股数与新公告不一致时不覆盖原值，相关研究字段转人工。单用 `--allotments` 仍只补股数。支持 `--documents` 及离线缓存。当前主要覆盖繁体中文配发结果的标准摘要，英文仅支持部分标签。OCR 或未通过发行条款核验的记录不自动填入研究值。

公告仅给上限或未列区间时，可加 `--prospectuses DIR`，该目录应含以五位代码命名的可信招股书 PDF 和 UTF-8 的 index.csv。每行填写上市日 date、五位股票代码 code、披露易原始链接 url。仅用本地原件前 5 页核对代码、港元区间与已知价格。招股书来源由使用者提供。只有上限时保留上限，固定价和仅有上限均不推算定价位置。

| 文件 | 如何使用 |
|---|---|
| research.csv | public_x 和 international_x 为公告披露的认购倍数，未扣减 1。market_cap_hkd 为上市时已发行总股数乘以发行价。position 为发行价在区间内的位置，0 代表下限，1 代表上限 |
| cornerstones.csv | 逐行列出投资者名称候选、实际获配股数、按发行价计算的港元金额、占绿鞋前发售股数比例、公告页码和链接 |
| research.json | 字段原文、页码、错误原因及分项证据，band_source 对应 manifest 中的招股书。各结果文件一同冻结，可用 pit 回读 |

`TOTAL_MATCHED` 表示明细与公告总计对平，`ROW_SUM_REVIEW` 表示缺少公告总计、各行获配比例可核对，仍须人工确认。两种情况的主体名称均须复核。不将非基石国际配售、禁售承诺或认购意向计入实际获配。未识别基石表时留空，不能推断为零。对无法对平的表，保留差异原因，不输出未经核准的金额。名称待核或字段不全时批次返回 2。详见[逐字段验收记录](hk-ipo-monitor/references/validation-v2.3.md)。

### 上市后表现

```bash
python3 -m hkipo update --month 2026-11 --aftermarket recent --research ytd --out runs/nov-prices
python3 hk-ipo-monitor/scripts/check.py runs/nov-prices
```

`--aftermarket` 只取核心 IPO。按上市日选取当月（`month`）、上月起（`recent`）、当年（`ytd`）或近 24 个月窗口内的指定起日（如 `2026-09-01`）。`recent` 便于复查上月 D20。遇长时间停牌可指定更早起日。仅用缓存时加 `--offline --cache 快照目录/raw`，如需另外联网取行情再加 `--fetch-quotes`。在线模式按板块与日期共享日报，主板先请求前 4 MiB，只有完整报价区段通过校验后才使用。原件、请求地址、哈希和下载异常见 raw 与 manifest。

| 输出 | 读法 |
| --- | --- |
| market_daily.csv | 逐日收盘价、成交股数、成交额（港元）、换手率、收益与来源。换手率分母为同次 `--research` 核实的上市时已发行总股数。分母缺失或跨年未覆盖时留空。 |
| market_returns.csv | D1、D5、D20 及首日收盘至 D5、D20 的回报。PENDING 表示尚未观察到足够成交日，GAP 或 CONFLICT 表示缺口或冲突阻断计算。 |
| market_monthly.csv | 按上市月份和观察期分组，月报优先读取本表。 |
| market_summary.csv | 选定区间合计。valid 含单源，matched_n 仅含该观察日有多源一致报价的样本。每组另列破发数、破发率、待成熟数、阻断数和超额回报有效数。 |
| market_issues.csv | 记录缺行情、来源异常和数值冲突。单源标志及金额和换手率缺口见逐日表和 manifest.aftermarket。 |

比例均用小数。个股采用不复权收盘价，超额回报为相对发行价的回报减去恒指从上市前一交易日收盘到观察日收盘的回报。分红、拆并股和股本变化须另核。单源、缺额、缺股本或局部冲突返回 2。全无可用行情或全部冲突时检查 3、4 等失败码。快照按实际入库时间冻结。详见[行情验收记录](hk-ipo-monitor/references/validation-v2.4.md)。

### 上市申请、月末排队与证监会备案

```bash
python3 -m hkipo update --month 2026-11 --pipeline recent --out runs/nov-pipeline
python3 hk-ipo-monitor/scripts/check.py runs/nov-pipeline
```

`--pipeline` 可选 `month`（当月）、`recent`（含当月共三个月）、`ytd` 或近 24 个月内的起始月份，例如 `2026-09`。可与 `--research`、`--aftermarket` 一起使用。默认不启用。离线复算使用 `--offline --cache 归档目录/raw`。只补采申请、月报与备案来源时另加 `--fetch-pipeline`。跨月回填需要全窗口的年度上市清单、申请索引、上月基数和备案分页。

| 文件 | 内容与限制 |
| --- | --- |
| pipeline_applications.csv | 每个板块、申请号一行。包含起始年份前一年的对照记录。列示首次可见日、同名旧申请号、前次状态、当前状态及观察日。 |
| pipeline_documents.csv | 申请版本（AP）、聆讯后资料集（PHIP）及修订文件。按文件登载日截断。无可用原件链接时保留索引来源。 |
| pipeline_queue.csv | 港交所月报。主板与 GEM 的在审、获批待上市、新受理、新上市以及受理至发出聆讯文件函的营业日中位数。其他类别分列，未结束月份留空。 |
| pipeline_notices.csv | 中国证监会通知书。按公开日入表，分列签发日、相隔日数和原文链接。区分赴港发行、介绍上市、仅全流通、其他市场与待核。 |
| pipeline_monthly.csv | 按月核对企业、文件和备案数量。文件流量限可见样本，申请号不能替代企业数，月末存量另取官方月报。 |
| pipeline_issues.csv | 未披露文件、缺页、来源较旧、无法判定日期及结构异常等待核项。 |

`FIRST_SEEN` 表示所查年份内首次看到这一名称的申请。相同规范化全名出现新申请号列作 `REFILE_CANDIDATE`，同号修订单列。PHIP 登载日说明已观察到原则批准的公开证据，实际聆讯日需要单独查证。状态取索引生成日，不能从申请日机械推算失效日期。用今天的索引回填旧月份时，晚于截止日的状态显示 `UNKNOWN_AS_OF`。历史回测应用 `pit` 读取当时已冻结的版本。详见[申请及备案验收](hk-ipo-monitor/references/validation-v2.5.md)。

### 行业与发行人中介

```bash
python3 -m hkipo update --month 2026-11 --profiles month --out runs/profiles-202611
python3 -m hkipo update --month 2026-11 --profiles ytd --research ytd \
  --prospectuses books --documents allotments --out runs/profiles-ytd-202611
```

第一条命令从披露易检索招股书。第二条使用本地原件，同时输出当月和年内数据。招股书目录需包含 `index.csv`（`date,code,url`，上市日、五位代码、披露易链接）及对应的五位代码 PDF，如 `00123.pdf`。线上仅支持直接 PDF，分卷网页需手动备好本地 PDF。离线可复用已索引的招股书，需联网补查时用 `--offline --fetch-profiles` 并指定年表缓存，不能同时传入本地招股书目录。

| 文件 | 如何使用 |
| --- | --- |
| profiles.csv | 每宗核心 IPO 一行。核对行业、状态、原建议、金额、中介和证据页。 |
| industry_summary.csv | 分行业复算家数、募资额与发行市值。`*_n` 为行业内有效宗数。`*_sample_share` 仅覆盖有值样本。全量占比留空时不得当作市场份额。 |
| adviser_mandates.csv | 核对机构原文、角色标题、招股书页码或港交所年表单元格。 |
| adviser_rank_core_ipo.csv | 分角色按宗数排名，分别列出已识别样本和全部核心 IPO 两个分母。 |
| profile_evidence.json | 保存原件摘要值、概要片段及参与各方章节，供重算及快照核验。 |
| profile_issues.csv | 查阅原件错误、未知机构、未分类和金额缺口。另查明细中的 `SUGGESTED`。 |

单次 `update` 可加 `--sector-review reviewed.csv`。列名为 `date,code,sector,reason,reviewer,url`，其中行业取自[分类字典](hk-ipo-monitor/references/profile_rules.json)，附判断理由、复核人和 HTTPS 证据链接。保留原建议，拒绝重复及范围外记录。离线使用带复核记录的快照时会复用该记录。只要仍有建议待审或字段缺失，就返回 2。非空样本的招股书全部读取失败时返回 3。详见[验证样本与局限](hk-ipo-monitor/references/validation-v2.6.md)。

### 十表 Excel 底稿

使用 `workbook` 从已冻结的采集结果或 `pit` 目录生成 Excel。Python 标准库直接写入 XLSX，导出过程不需要联网、安装 Office、连接数据库或提供旧工作簿。

```bash
python3 -m hkipo update --month 2026-11 --research ytd --profiles ytd \
  --aftermarket recent --pipeline recent --out runs/202611
python3 -m hkipo workbook --file runs/202611 --out HK_IPO_Monitor_202611_v1.xlsx
```

采集返回 2 时仍可导出待核版。导出会重验来源、输出摘要及各模块勾稽。目录需包含原始文件、清单和全部导出文件。遇到改动、未冻结批次、重复目标或无效历史时拒绝写入。输出文件先写到临时目录，再一次性发布，目标文件系统须支持硬链接。

当前采集窗口为 24 个月。若已有更早冻结的批次，可重复传入 `--history` 将募资趋势向前延展至当年及此前三个日历年。例如在当期采集前已保存 2024 年末和 2025 年末批次，可运行

```bash
python3 -m hkipo workbook --file runs/202611 --history runs/202412 \
  --history runs/202512 --out HK_IPO_Monitor_202611_v2.xlsx
```

旧快照只能补充较新窗口开始日以前的发行，不能补回后来已经移除的项目。旧快照的实际可用时间不得晚于主快照。需要补历史时，先准备历史快照，再重新采集当期。历史表仅补量价，保荐榜仍使用本期滚动窗口。样本有缺口时，趋势表示已核小计。

| 工作表 | 复核重点 |
| --- | --- |
| 月度总览 | 质量检查、当月成交表现、十表导航、采集日期与修订记录 |
| 发行明细 | 核心 IPO 量价、定价、认购、行业、顾问、发行市值及 D1、D5、D20 |
| 保荐份额 | 逐笔均分，区分已核样本占比与全市场份额，表下列出核心榜 |
| 基石获配 | 获配股数、金额、占发售量比例、原文页码及名称待核状态 |
| 交易行情 | 逐日收盘、成交、回报、超额回报、来源及各上市月份样本数 |
| 申请进度 | 月末在审及获批存量、申请和备案文件、主体记录 |
| 募资趋势 | 四年单月与累计募资、行业样本分布 |
| AH 溢价 | 指数收盘、A 股溢价和 H 股隐含折价 |
| 历年发行 | 与本年分开保存的历史核心发行量价、原始链接 |
| 保荐人排名 | 全口径滚动席位排名、逐笔来源及四类发行人中介排名 |

核心或历史快照待核、模块未采集、历史覆盖不足等情况会输出待核版并返回 2。`workbook` 只读快照，修改 Excel 不会更改源记录。蓝色数值来自快照，绿色表示跨表公式。核心榜、部分分组统计及证据状态以快照为准。正式修订时在上游核准，再重新生成底稿。详见[验收与已知限制](hk-ipo-monitor/references/validation-v2.7.md)。

### 跨月回填与快照

```bash
python3 -m hkipo backfill --from 2026-10 --to 2026-11 --out runs/replay
python3 -m hkipo restore --run-id RUN_ID --out runs/restored
```

将 RUN_ID 换成 manifest 中的 run_id。回填时同一批次的每个文件只下载一次，按月保留明细及状态，遇 3–5 停止。独立更新会重新获取年表以发现修订，数据库按 SHA-256 去重原件。restore 恢复该批次的源文件，离线重算仍使用所选数据库的审核结果。新快照回读校验哈希，旧缓存无清单时按当前字节建立记录。数据库保存下载时间和源表截至日，未知的官方发布时间留空。版本标识为内容摘要。使用当下的年表回填可能包含后续修订。

### 按信息截止时间查询

`update` 和 `backfill` 会冻结退出码 0、2 的结果。按统计日编号，保存原件、明细、排名、配发证据和差异报告。3–5 的失败批次只留诊断记录。查询以本地冻结时间为准，不能通过今天回填的数据还原多年前的披露情况。

```bash
python3 -m hkipo snapshots
python3 -m hkipo pit --as-of 2026-11-30 --known-at 2026-12-01T09:00:00+08:00 --out runs/nov-as-known
python3 -m hkipo diff --base-run OLD_ID --run-id NEW_ID --out runs/comparison
```

`snapshots` 依次列出统计日、版号、冻结时间、状态、运行编号。示例要求截至 12 月 1 日上午 9 点已冻结 11 月末的版本，缺少时返回 4。可加 `--run-id` 固定合格版本。截止时刻必须带时区。查询和比较使用只读连接，保留原始状态码。升级后首次采集自动添加数据表，v2.0 和 v2.1 的历史运行仍可用 restore 恢复原件，不追记为当时已冻结的版本。

程序优先与同一统计日上一版比较，否则选择较早统计日中最近的一版。首次只建基准。差异包括新增、补录、撤销待核、来源覆盖待核、窗口移出、量价与机构变动及同日指数修订。显示原值、新值与同名文件的哈希变化。查看 [v2.2 验收和口径](hk-ipo-monitor/references/validation-v2.2.md)。

## 在代理中使用

将 [hk-ipo-monitor](hk-ipo-monitor) 整个子目录安装到支持 SKILL.md 的客户端。提供上期文件可沿用其样式和公式。首次使用也可从零开始。

> 使用 $hk-ipo-monitor 生成 2026 年 11 月香港 IPO 月报，按上市日归集，核对保荐人全口径榜与核心 IPO 的差异，交付 PDF 和 Excel，列出数据缺口。

月报涵盖市场概览、四年累计募资曲线、行业分布、排队与审批、发行定价、AH 价差、保荐份额与明细、基石、中介机构、认购及交易表现。按 [交付规范](hk-ipo-monitor/references/report.md) 统一制表和校验。完整报告需要代理具备网页、文档与表格处理能力。

## 定时运行

在代理的调度器里设置 Asia/Shanghai、每月最后一个自然日收市后，调用上述任务并以触发月份为目标月。iCalendar 规则为 `FREQ=MONTHLY;BYMONTHDAY=-1`。自动化由每位使用者单独配置，项目不含任何账户授权。

只需本地证据采集时，可在使用北京时间的主机上将下列任务加入 crontab。程序会判断大小月和闰年。完整报告仍由代理执行。两种调度按需选择，避免重复。

```cron
0 21 28-31 * * cd /path/to/hk-ipo-monitor && python3 hk-ipo-monitor/scripts/monitor.py --month-end-only --out "runs/$(date +\%Y\%m\%d)"
```

## 贡献和许可

欢迎提交可重现的问题与不含个人数据的最小测试。调整字段映射时请附公开文件出处、日期及差异原因。测试使用合成样本。公开样例仅使用经复核的公开信息。私人月报、工作底稿、原始数据快照及账户凭证请保留在本地。

[MIT 许可证](LICENSE) 适用于本项目代码与文档。第三方数据、公告和商标归各自权利人所有。项目独立维护，与交易所及指数公司无隶属关系。

## English

[Download the March 2025 sample report (PDF, Chinese)](https://github.com/billyzly/hk-ipo-monitor/raw/refs/heads/main/examples/HK_IPO_Monitor_202503_Sample.pdf) · [Report and Excel previews](#公开月报样例) · [Validation example](#数据质量检查示例)

### What does it measure?

HK IPO Monitor follows Hong Kong IPOs from the first public filing to the twentieth trading day. The research workflow covers issuance, sector mix, pricing, the listing pipeline, sponsors, cornerstone allocations, advisers, subscriptions, aftermarket returns and the Hang Seng Stock Connect China AH Premium Index (HSAHP).

The project combines a **standalone Python collector** with a **research agent skill**. The collector downloads public records, matches issuers by listing date and stock code, and flags gaps. An agent with web, PDF and spreadsheet tools then checks prospectuses, allotment results and amendments before preparing a Chinese monthly report and a source-linked workbook. You can use the CSV outputs on their own. The illustrated research reports include additional reviewed data and calculations.

### Why the numbers differ

| Question | Method |
| --- | --- |
| How much did issuers raise? | Multiply the final price by the shares offered before any over-allotment option is exercised. Keep missing inputs blank. |
| Who sponsored each listing? | Count one mandate per sponsor and issuer. Divide proceeds equally among joint sponsors for the fundraising table. |
| Why are the league tables different? | The wider listing table also covers sponsored introductions, depositary receipts and de-SPAC transactions. It reports rolling 24-month, 12-month and year-to-date counts. |
| How large is the H-share discount? | At an index level of 125, the A-share premium is 25% and the implied H-share discount is 20%, calculated as 1 − 100 / 125. |

### Getting started

Run from the repository root with Python 3.10+ and curl. Allotment and prospectus parsing use Poppler. Optional Tesseract OCR always requires review. See the [quick start](#快速运行) for examples.

1. **Collect.** Run `python3 -m hkipo update --month 2026-11` without a workbook. SQLite stores input bytes by content hash and facts by run. Read the manifest before citing any totals. The seat-count file is now `sponsor_rank_all_mandates.csv`.
2. **Review.** Add `--allotments month` or `--allotments ytd` to check missing terms. Check unresolved items and amendments against filings. Import reviewed rows via `import-csv --file reviewed.csv` or `import-excel --file verified.xlsx`. Run update again with the same database and a fresh output folder.
3. **Reconcile.** Both collection and validation return 2 for incomplete evidence, 3 for missing essential sources, 4 for validation errors and 5 for changed schemas. Only 0 signifies completion for the collection scope. Historical backfills may include revisions.
4. **Report.** Install the complete [skill directory](hk-ipo-monitor) in a compatible client. Ask the agent to verify the target month, reconcile the sponsor tables and deliver a PDF and a workbook with links. If evidence is incomplete, label the results provisional and list the gaps.

Use `snapshots` to list frozen runs. Query `pit --as-of YYYY-MM-DD --known-at TIMESTAMP --out DIR` with a timezone-aware cutoff. Only versions actually captured by then qualify. Backfilling today does not establish historical availability. See changes.md and changes.json for differences.

Add `--research month` or `--research ytd` for reported subscription multiples, pricing, market capitalisation and cornerstone allocations. Missing tables remain blank. Reconcile investor identities manually. Optional local prospectus PDFs require `--prospectuses DIR` and a source index.

Use `--aftermarket recent` to refresh the current and previous listing cohorts. D1, D5 and D20 count traded sessions. A missing quotation blocks later ordinals until resolved. Monthly summaries separate valid observations from pending and blocked deals. The matched subset requires multiple sources to agree on that session’s unadjusted close and share volume. The optional turnover ratio requires issued shares from the same research run.

Use `--pipeline recent` to collect three months of application proofs, post-hearing information packs, official HKEX queue figures and CSRC disclosures. First appearances and possible refilings are based on the available name history. The queue comes from the official monthly report. CSRC flows use publication dates, with signature dates reported separately. Later application statuses are withheld on historical backfills.

Use `--profiles month` or `--profiles ytd` for sector suggestions, issuer counsel by jurisdiction, reporting accountants and industry consultants. Add `--research` with the same scope for market capitalisation. Review suggestions before publication. The sector tables distinguish observed amounts from full coverage. The [validation notes](hk-ipo-monitor/references/validation-v2.6.md) describe the labelled sample and exceptions.

Run `python3 -m hkipo workbook --file runs/202611 --out HK_IPO_Monitor_202611_v1.xlsx` to export a sealed evidence directory as a ten-sheet workbook. No spreadsheet application or third-party Python package is required. Optional `--history` directories extend the fundraising series using only snapshots available by the selected run. Partial workbooks return 2. See the [validation record](hk-ipo-monitor/references/validation-v2.7.md).

### Sources and scheduling

Start with [HKEXnews](https://www.hkexnews.hk/), [HKEX statistics](https://www.hkex.com.hk/), [CSRC notices](https://www.csrc.gov.cn/) and [Hang Seng Indexes](https://www.hsi.com.hk/). The [methodology](hk-ipo-monitor/references/method.md) and [report checklist](hk-ipo-monitor/references/report.md) are in Chinese.

Configure your scheduler for the last calendar day of each month after market close in Asia/Shanghai. The [cron example](#定时运行) runs the collector only. The full reporting workflow requires a separately configured agent. Retain dated snapshots for historical comparisons because publishers can revise their files.

### Contributing and license

Run `python3 -m unittest discover -s tests -v` before submitting a change. Provide synthetic test cases and links to public documentation. Keep source downloads, private workbooks, reports and credentials out of commits.

The [MIT License](LICENSE) covers the code and documentation. Third-party data and trademarks remain subject to their owners' terms. This independent project is unaffiliated with the exchange and index provider.
