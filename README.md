# 🎰 彩票智能选号系统 V1（福彩3D / 排列三）

技能 **lottery-analysis-smart** —— 聚焦中国彩票 **福彩3D / 排列三** 的数据分析、随机性统计体检与智能选号。

## ⚠️ 数学声明（必读）

**彩票开奖是独立随机事件。** 每期开奖号码与历史数据无关，任何分析都不能提高命中率。

本项目的价值在于**工程可靠性、统计严谨性与选号质量**而非预测：让号码组合符合概率分布、避免极端组合，并在多模式与随机基线之间做有依据的对照。**不构成任何投注建议。**

## V1 核心特性

| 类别 | V1 特性 |
|:---|:---|
| **聚焦与降噪** | 仅保留福彩3D / 排列三，结构清晰精简 |
| **稳定与容错** | 修复跨年丢历史、全局正则字段错位、共享 cookie 冲突、质量底线空/全无效/全重叠崩溃与金银码撞号、回测未来数据泄漏与成本漏算；消除裸 `except:` 与静默吞错 |
| **统一固定格式** | `base` / `stat` / `ensemble` 三档模式共用 `format_3d_report()` + `format_full_report()`，输出格式已由单元测试逐行锁定 |
| **统计检验与回测** | 内置 `stats_diagnostics.py`（χ² / 游程 / Holm 校正 / 双侧二项检验），`run_backtest.py` 默认附带 `random` 随机基线 |
| **可移植性与测试** | 无第三方依赖、无硬编码本机路径，含 `LICENSE`（MIT）与离线单元测试 `tests/test_core.py` |

## 三档选号模式

| 参数 | 说明 | 单次耗时 |
|:---|:---|:---|
| `base` | Dirichlet 先验平滑（α=3）+ 指数衰减 + 复隔中 + 12 维评分 + 质量底线 | ~0.03s |
| `stat` | Markov1/2、联合分布、几何遗漏、ACF、Regime、Bootstrap | ~3s |
| `ensemble`（默认） | `base` + `stat` 各自独立生成候选，Borda 计数 + 归一化得分融合 | ~3s |

## 使用方法

```bash
cd scripts

# V1 · ensemble 默认模式
python run_analysis.py --games 3d,35 --count 100 --mode ensemble --seed 42

# 指定单模式
python run_analysis.py --games 3d --count 100 --mode stat

# 三档模式 + random 随机基线横向回测
python run_backtest.py --games 3d,35 --count 200 --train 100 --test 1 --step 5
```

| 彩种代码 | 彩种 | 数据源 |
|:---:|:---|:---|
| `3d` | 福彩3D | cwl.gov.cn |
| `35` | 排列三 | sporttery.cn |

## 已知限制

- 3D/排三在小样本测试点下，各模式与 `random` 基线的差异通常处于随机噪声范围内（可看 `直选vs理论p`）。
- 回测 ROI 恒为负是正常现象；样本 <30 时奖金类指标不可信，应结合连续命中指标与随机基线对照。

## 目录结构

```
├── SKILL.md                    # skill 定义（V1）
├── scripts/
│   ├── run_analysis.py         # 入口：数据获取 + 分析 + 质量底线 + 固定格式输出
│   ├── run_backtest.py         # 滚动回测对比（含 random 基线与二项检验）
│   ├── lottery_analysis.py     # 数据获取（fetch_3d / fetch_pl3）
│   ├── smart_selector.py       # base 模式（Dirichlet 先验平滑 + 质量底线）
│   ├── smart_selector_v4.py    # stat 模式
│   ├── ensemble.py             # base + stat Borda 集成（支持降级原因上报）
│   ├── stats_diagnostics.py    # χ² / 游程 / Holm 校正 / 双侧二项检验
│   └── backtest.py             # 3D/排三滚动回测框架
├── references/                 # 数据源、分析维度、选号策略参考文档
├── templates/output_format.md  # 输出格式模板（V1，已锁定）
├── tests/test_core.py          # 离线单元测试与回归测试
└── LICENSE                     # MIT 许可证
```

### 运行离线测试

```bash
python -m unittest discover -s tests -v
```

## License

MIT
