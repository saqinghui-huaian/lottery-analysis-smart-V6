---
name: lottery-analysis-smart
description: >
  分析中国彩票开奖数据（福彩3D、排列三）— 从官方API获取数据，
  计算统计指标（频率、和值、奇偶、跨度、012路、形态、遗漏）。
  提供三档模式：base（Dirichlet先验平滑+指数衰减+复隔中+多策略共识）、
  stat（Markov/联合分布/几何遗漏/ACF/Regime/Bootstrap）、
  ensemble（base+stat Borda 集成，默认推荐），并支持随机性假设检验与滚动回测对比。
version: 1.0.0
author: saqinghui-huaian
license: MIT
metadata:
  hermes:
    tags: [lottery, data-analysis, statistics, number-recommendation]
    related_skills: [data-analysis]
---

# 彩票数据分析 & 智能选号 V1

聚焦 **福彩3D / 排列三**，从官方 API 获取开奖数据，基于概率分布进行统计分析和智能选号。

## 数学声明（必读）

**彩票开奖是独立随机事件。** 每期开奖号码与历史数据无关，任何分析都不能提高命中率。

1. **预测不可能**：历史数据不能预测未来。
2. **选号有策略**：只用于让号码组合符合概率分布、避免极端组合。
3. **遗漏回补属赌徒谬误**：仅作为描述性统计保留，不作为主要选号依据（仅极端遗漏 ≥20 期在分析逻辑中提及）。

| 指标（3位独立均匀0-9） | 理论值 |
|:---|:---|
| 组六 / 组三 / 豹子 | **72.0%** / **27.0%** / **1.0%** |
| 和值 7–20 / 跨度 4–7 | **83.2%** / **56.4%** |
| 和值均值 / 跨度均值 | **13.5** / **4.95** |
| 奇偶比 2:1 或 1:2 / 大小比 2:1 或 1:2 | 各 **37.5%** |
| 0路(0,3,6,9) / 1路(1,4,7) / 2路(2,5,8) | **40%** / **30%** / **30%** |
| 单数字遗漏期望 / P(≥15期) / P(≥20期) | **9期** / **20.6%** / **12.2%** |

## 支持的彩种

| 彩种 | 代码 | 常用别名 | 数据源 | 函数 |
|:---|:---:|:---|:---|:---|
| 福彩3D | `3d` | `3D` / `福彩3D` | cwl.gov.cn | `fetch_3d()` |
| 排列三 | `35` | `pl3` / `PL3` / `排列三` / `排三` | sporttery.cn | `fetch_pl3()` |

不在上表中的彩种不支持，直接告知用户。未指定彩种时默认分析 `3d,35` 或先询问用户。

## 执行方式

禁止手动计算或复用旧会话结果；**每次请求都必须实时运行脚本**（以本 skill 根目录为 `<skill-dir>`）：

```bash
cd <skill-dir>/scripts

# 默认推荐：ensemble 集成模式（带 --seed 可复现）
python run_analysis.py --games 3d,35 --count 100 --mode ensemble

# 指定单模式
python run_analysis.py --games 3d,35 --count 100 --mode base
python run_analysis.py --games 3d --count 100 --mode stat
```

- 多个彩种用逗号分隔；报告顺序固定为 `3d → 35`。
- `--mode` 缺省为 `ensemble`，可选 `base | stat | ensemble`。
- `--seed N` 固定随机种子；需要留档或核对同一期清单时务必传入。
- 若 `stat`/`ensemble` 模块缺失或运行异常，会自动降级到 `base`，并在 `stderr` 打印模式来源与降级原因。
- **固定统一格式**：`base`/`stat`/`ensemble` 统一走 `format_3d_report()`，金码/银码各两注（`XXX / XXX`），输出完整遗漏/和尾/跨度/热冷/伴随/012路/形态/奇偶大小分析逻辑，不额外插入其他段落。
- 脚本输出即最终回复，**原样输出**，不要删改或复写号码。

### 选号模式

| 模式 | 核心方法 | 约耗时 |
|:---|:---|:---:|
| `base` | Dirichlet 先验平滑（α=3）+ 指数衰减 + 复隔中 + 12 维评分 + 8 策略共识 | ~0.03s |
| `stat` | Markov1/2、联合分布、几何遗漏、ACF、Regime、Bootstrap | ~3s |
| `ensemble`（默认） | `base` + `stat` 各自独立生成候选，Borda 计数 + 归一化得分融合 | ~3s |

统计随机性检验（`stats_diagnostics.py`）用于离线/回测评估（`run_backtest.py`），不改变日常选号报告的原版排版格式。

### 滚动回测对比

```bash
python run_backtest.py --games 3d,35 --count 200 --train 100 --test 1 --step 5
python run_backtest.py --games 3d --count 200 --modes base,ensemble,random --seed 42 --json
```

参数：`--games`（默认 `3d,35`）、`--count`（`200`）、`--modes`（`base,stat,ensemble,random`）、`--train`（`100`）、`--test`（`1`）、`--step`（`10`）、`--seed`、`--json`。

说明：彩票为负期望游戏，回测 ROI 恒为负属正常；默认附带 `random` 随机基线与双侧精确二项检验（`直选vs理论p`），仅用于横向对比模型相对表现。

## 输出前自检（必做）

1. 本次请求确实执行了 `python run_analysis.py`，而非复用记忆/历史输出。
2. 末尾存在 `⏱️ 生成时间：YYYY-MM-DD HH:MM:SS`，且为当前时间。
3. 最新开奖期号符合预期（未倒退）；若需核对 `stderr`，确认未出现异常降级或 API 失败提示。
4. 10 注清单满足脚本层质量底线（见下）。

## 脚本层质量底线（勿回退）

`smart_selector.enforce_gold_silver()` 是所有 3D/排三合格清单的唯一出口；`run_analysis.py` 的 `base` 路径直接调用它，`stat` / `ensemble` 路径经 `apply_quality_floor()` 统一接管：

1. **组合级去重**：`tuple(sorted(nums))` 相同视为同一注，保留高分者。
2. **金码/银码占位**：金码、银码必须出现在 10 注清单内，且两者数字集合交集 ≤ 1。
3. **质量底线**：跨度 3–8、和值 6–23。
4. **0–9 全覆盖**：十个数字各至少出现 1 注。
5. **分散度上限**：单个数字出现注数 ≤ 5（实现中替换判定须使用 `max(base[d], max_repeat)`）。

## 输出格式概要

完整模板见 `templates/output_format.md`：

- 3D / 排列三：4 列表格（序号 / 号码 / 和值 / 跨度），10 行 + 分析逻辑与随机性检验 bullet。
- 只输出用户要求的彩种；先福彩3D，后排列三。

## 数据源与已知限制

详见 `references/data-sources.md`：

- `sporttery.cn` 需使用 mobile UA + Referer 绕过 WAF；跨年期号按数值降序连续排序，不在年初丢弃去年数据。
- `cwl.gov.cn` 需使用 `curl`（`urllib` 会 302 死循环），`issueCount` 留空；返回 JSON 含控制字符时会先清洗控制字符再走 `json.loads`，失败则按对象块逐条正则提取。

## 脚本目录

```
scripts/
├── run_analysis.py        # 入口：数据获取 + 分析 + 质量底线 + 格式化输出
├── run_backtest.py        # 滚动回测对比（含 random 基线与二项检验）
├── lottery_analysis.py    # 数据获取（fetch_3d / fetch_pl3）
├── smart_selector.py      # 3D/排三 base 模式（Dirichlet 先验平滑 + 12 维评分 + 质量底线）
├── smart_selector_v4.py   # 3D/排三 stat 模式（Markov / 联合分布 / ACF / Regime / Bootstrap）
├── ensemble.py            # base + stat Borda 集成（支持降级原因上报）
├── stats_diagnostics.py   # 随机性检验（χ²/游程/Holm校正/双侧二项检验）
└── backtest.py            # 3D/排三滚动回测框架
tests/
└── test_core.py           # 离线单元测试（约束、集成、降级、解析、回测、统计）
```
