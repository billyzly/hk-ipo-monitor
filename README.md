# HK IPO Monitor

**香港 IPO 月度研究工具 · Hong Kong IPO research toolkit**

[中文介绍](#中文介绍) · [English overview](#english) · [快速运行](#快速运行) · [MIT](LICENSE)

Track Hong Kong IPO proceeds, sponsor mandates and the AH premium from public filings. Follow the evidence from each listing to a monthly report and a source-linked workbook.

## 中文介绍

[使用说明](hk-ipo-monitor/SKILL.md) · [数据口径](hk-ipo-monitor/references/method.md) · [报告结构与验收](hk-ipo-monitor/references/report.md)

从香港交易所的新上市清单出发，追踪每家发行人、每个保荐席位和每一笔募资额。用这套工作流可以回答三个常见问题。这个月究竟有多少家公司完成募资？为什么两张保荐人榜单的数量不同？AH 股价差处于年内什么位置？

Python 脚本采集和核对结构化证据。支持 Skill 的研究代理继续查阅发行文件，核对例外，完成带来源的中文 PDF 和 Excel。即使没有代理，也可以独立运行脚本获取 CSV 与核查清单。

## 流程

```mermaid
flowchart TD
    A[确定月末与统计窗口] --> B[下载主板中英文及 GEM 新上市报告]
    A --> C[获取恒生 HSAHP 收盘序列]
    B --> D[匹配上市日与代码、归并保荐人]
    D --> E[核对配发公告和绿鞋前股数]
    D --> F[计算滚动榜单与核心 IPO 样本]
    E --> G[代理核对招股书、备案、排队、基石与交易]
    F --> G
    G --> H[复算总额、日期与来源]
    C --> H
    H --> I{关键证据齐备}
    I -->|是| J[生成月报和可追溯底稿]
    I -->|否| K[注明缺口并保留初版]
    K --> L[下期补录与版本对照]
```

## 快速运行

Python 3.10+、curl 和 Poppler 的 pdftotext。脚本只用 Python 标准库。macOS 可用 brew install poppler，Ubuntu 可用 sudo apt-get install poppler-utils。以下命令在项目根目录执行。

```bash
git clone https://github.com/billyzly/hk-ipo-monitor.git
cd hk-ipo-monitor
python3 -m unittest discover -s tests -v
D=hk-ipo-monitor/scripts
M=2026-11
OUT="runs/$M-$(date +%s)"
python3 "$D/monitor.py" --month "$M" --out "$OUT"
python3 "$D/allotments.py" "$OUT"
python3 "$D/check.py" "$OUT"
```

换成目标年月即可。每次运行使用新的输出目录。下载阶段请遵循数据提供方的访问条件。遇到临时错误，先检查 manifest 中的对应来源。配发索引查不到时脚本尝试前一工作日，跨假期、扫描版和更正公告需要通过代码搜索复核。

| 文件 | 用途 |
| --- | --- |
| manifest.json | 统计截止日、下载时间、源地址、内容摘要、覆盖情况和待核项目 |
| listings.csv | 每笔上市的类别、价格、股数、募资额及原表位置 |
| sponsors.csv · rank.csv | 保荐法人明细与 24 个月、12 个月、年内排名 |
| hsahp.csv | 从去年同月末至本月末的日收盘序列 |
| candidates.csv | 配发股数候选、公告页码和核对上下文 |
| raw/ · allotments/ | 本地快照，默认排除在版本控制之外 |

初次运行没有历史底稿时，尚未核实的股数和金额留空。配发候选只证明数字相加吻合，还要确认对应的是最终全球发售数量。用 --ytd 查当年缺口。已核工作簿可通过 --prior 传入，第二表的 B/D/F/G 为代码、上市日、发行价和发售单位，配发公告链接位于 W 或 AK 列，第九表的 B/C/F/G/K 为历史上市日、代码、发行价、数量、公告链接。详见 [脚本](hk-ipo-monitor/scripts/monitor.py) 中的 carry。按相同日期、代码和价格复用有披露易链接的数量，遇到更正公告需先修订底稿。

```bash
python3 "$D/monitor.py" --month "$M" --offline --cache "$OUT/raw" \
  --prior /path/to/verified.xlsx --out "$OUT-verified"
python3 "$D/check.py" "$OUT-verified" --strict
```

严格模式在有待核项时返回退出码 2，结构或合计错误返回非零。即使检查通过，也要核对公告与出版时点。回溯使用今天下载的年表会包含后续修订。需要还原历史可用信息时，使用当时保存的快照。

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

欢迎提交可重现的问题与不含个人数据的最小测试。调整字段映射时请附公开文件出处、日期及差异原因。测试使用合成样本。只提交源代码、测试和文档。保留原始报告、账户、数据快照、凭证和生成结果在本地。

[MIT 许可证](LICENSE) 适用于本项目代码与文档。第三方数据、公告和商标归各自权利人所有。项目独立维护，与交易所及指数公司无隶属关系。

## English

### What does it measure?

HK IPO Monitor follows Hong Kong IPOs from the first public filing to the twentieth trading day. The research workflow covers issuance, sector mix, pricing, the listing pipeline, sponsors, cornerstone allocations, advisers, subscriptions, aftermarket returns and the Hang Seng Stock Connect China AH Premium Index (HSAHP).

The project combines a **standalone Python collector** with a **research agent skill**. The collector downloads public records, matches issuers by listing date and stock code, and flags gaps. An agent with web, PDF and spreadsheet tools then checks prospectuses, allotment results and amendments before preparing a Chinese monthly report and a source-linked workbook. You can use the CSV outputs on their own.

### Why the numbers differ

| Question | Method |
| --- | --- |
| How much did issuers raise? | Multiply the final price by the shares offered before any over-allotment option is exercised. Keep missing inputs blank. |
| Who sponsored each listing? | Count one mandate per sponsor and issuer. Divide proceeds equally among joint sponsors for the fundraising table. |
| Why are the league tables different? | The wider listing table also covers sponsored introductions, depositary receipts and de-SPAC transactions. It reports rolling 24-month, 12-month and year-to-date counts. |
| How large is the H-share discount? | At an index level of 125, the A-share premium is 25% and the implied H-share discount is 20%, calculated as 1 − 100 / 125. |

### Getting started

Use Python 3.10 or newer, curl and Poppler's `pdftotext`. The Python scripts use only the standard library. Run the [quick start](#快速运行) from the repository root. Change `M` to the reporting month and use a fresh output directory for each run.

1. **Collect.** `monitor.py` reads Main Board and GEM reports and the index series. Review `manifest.json` for source URLs, coverage and unresolved items. The output includes `listings.csv`, `sponsors.csv`, `rank.csv` and `hsahp.csv`.
2. **Verify.** `allotments.py` looks for missing offer sizes. Check every candidate against the linked PDF page before accepting it. Use `--ytd` to include earlier months. A sum that matches can still describe a different share count.
3. **Reconcile.** Use `--prior` with a verified workbook in a supported layout. Sheet 2 uses B/D/F/G for code, listing date, price and units, with the filing link in W or AK. Sheet 9 uses B/C/F/G/K for date, code, price, units and filing link. Headers are checked in Chinese. Run `check.py` on the output directory. In strict mode, exit code 2 indicates unresolved review items.
4. **Report.** Install the complete [skill directory](hk-ipo-monitor) in a compatible client. Ask the agent to verify the target month, reconcile the two sponsor tables and deliver a PDF and a workbook with links. If evidence is incomplete, label the results provisional and list the gaps.

### Sources and scheduling

Start with [HKEXnews](https://www.hkexnews.hk/), [HKEX statistics](https://www.hkex.com.hk/), [CSRC notices](https://www.csrc.gov.cn/) and [Hang Seng Indexes](https://www.hsi.com.hk/). The [methodology](hk-ipo-monitor/references/method.md) and [report checklist](hk-ipo-monitor/references/report.md) are in Chinese.

Configure your scheduler for the last calendar day of each month after market close in Asia/Shanghai. The [cron example](#定时运行) runs the collector only. The full reporting workflow requires a separately configured agent. Retain dated snapshots for historical comparisons because publishers can revise their files.

### Contributing and license

Run `python3 -m unittest discover -s tests -v` before submitting a change. Provide synthetic test cases and links to public documentation. Keep source downloads, private workbooks, reports and credentials out of commits.

The [MIT License](LICENSE) covers the code and documentation. Third-party data and trademarks remain subject to their owners' terms. This independent project is unaffiliated with the exchange and index provider.
