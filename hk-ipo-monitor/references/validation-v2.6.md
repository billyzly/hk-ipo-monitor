# v2.6 行业与发行人中介验收

截至 2026 年 12 月 27 日，年内本地样本包含 132 宗核心 IPO，其中 12 月 7 宗。132 份中文招股书均通过封面代码检查。按上市日和五位代码匹配底稿，未发现漏单或多单。结果为 PARTIAL（退出码 2）。行业建议有待复核，6 宗发行条款尚未核准，2 宗内地律师缺少明确映射。

## 与已有底稿逐项比对

| 字段 | 有标签 | 相符 | 差异 | 空标签 |
| --- | ---: | ---: | ---: | ---: |
| 行业原建议 | 132 | 131 | 1 | 0 |
| 申报会计师 | 132 | 132 | 0 | 0 |
| 发行人内地律师 | 130 | 129 | 1 | 2 |
| 发行人香港律师 | 132 | 132 | 0 | 0 |
| 行业顾问 | 132 | 132 | 0 | 0 |

前 9 个月 114 宗用于开发。10 至 12 月 18 宗首轮比对时，行业有 14 宗相符、3 宗未分类、1 宗不同。修订产品用语和多栏解析后，在同一批样本上回归，行业相符 17 宗。年内汇总包含开发和调试样本，只反映底稿一致性。后续应固定字典版本，使用新披露且未参与调试的样本评估泛化能力。

- [02065 招股书](https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1030/2026103002355_c.htm)的概要同时说明机器人解决方案和自研专用 SoC。程序建议智能制造，底稿为半导体。保留分歧，发布前复核主要收入来源。该链接为分卷入口，页码按本地 PDF 计算。
- 00668 的[招股书第 77 页](https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0623/2026062300038_c.pdf#page=77)列海问为发行人中国法律顾问，[第 79 页](https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0623/2026062300038_c.pdf#page=79)列通商为承销商一方顾问。按发行人归属保留海问，底稿记录的通商仍计作差异。
- 08610 和 07682 的内地律师标签和提取值均为空，不计入相符数，也不据此推断没有聘请律师。

## 汇总、检索与快照

- 09611、02729、02726、01187、07688、09630 缺少核准发行条款。年内有效金额样本 126 宗，12 月 7 宗。分别以底稿发行价乘绿鞋前发售股数和上市股本，复算两个期间的募资额、发行市值，与各行业合计差额均为零。两个期间的完整金额份额均留空，年表覆盖仍待确认。
- 按角色重计机构宗数、并列名次、已识别数和全部核心 IPO 分母。各角色样本内份额加总为 100%（允许小数舍入误差）。
- 全样本使用本地原件。另对 03275 做在线抽查，标题检索为空后通过日期窗口找到文件，下载件与本地 PDF 的 SHA-256 相同。此项只验证单个案例。
- 按快照首次可用时间执行 pit，新增六个输出与初始文件逐字节相同。快照记录本次采集可见的内容，无法证明更早日期已经可见。

## 复跑

本地准备年表及指数缓存、配发原件、带索引的招股书和复核标签。目录结构见 [README](../../README.md)。标签为 UTF-8 CSV，列名为 date,code,sector,accountant,prc_law,hk_law,consultant。保留代码前导零。原件、底稿和逐笔标签未随代码分发。

```bash
python3 -m unittest discover -s tests -b
python3 -m hkipo update --as-of 2026-12-27 --offline --cache cache/raw \
  --db validation.sqlite --research ytd --profiles ytd \
  --documents allotments --prospectuses books --out runs/validation
python3 hk-ipo-monitor/scripts/check.py runs/validation
python3 hk-ipo-monitor/scripts/evaluate_profiles.py runs/validation labels.csv
python3 hk-ipo-monitor/scripts/evaluate_profiles.py runs/validation labels.csv --start 2026-10-01
```

采集和核对的退出码 2 表示仍需复核。评分器单独返回 2 表示存在差异、缺项或额外值。评分直接读取 suggested_sector，复核覆盖不会抬高原始建议的分数。可用 --start 和 --end 选择含首尾日期的期间。评分器拒绝重复主键和空参考区间。
