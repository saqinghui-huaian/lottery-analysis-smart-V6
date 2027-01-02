#!/usr/bin/env python3
"""
回测对比脚本 — base vs stat vs ensemble vs random（福彩3D / 排列三）
=================================================================

对福彩3D / 排列三做滚动回测，横向对比各模式与随机基线的实际表现。

用法：
    python run_backtest.py --games 3d,35 --count 200 --train 100 --test 1 --step 10
    python run_backtest.py --games 3d --modes base,ensemble,random

注意：彩票为负期望游戏，ROI 恒为负属正常。本脚本的价值在于
**横向对比不同模型的相对表现**，而非证明任何策略可以盈利。
"""

import argparse
import io
import json
import os
import random
import sys
from typing import Callable, Dict, List

if sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', line_buffering=True)
if sys.stderr.encoding.lower() != 'utf-8':
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', line_buffering=True)

SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SKILL_DIR)

from lottery_analysis import fetch_3d, fetch_pl3
from backtest import backtest_3d
from stats_diagnostics import binomial_test_two_sided
from smart_selector import SmartNumberSelector

try:
    from smart_selector_v4 import SmartNumberSelectorV4
except Exception as e:
    SmartNumberSelectorV4 = None
    print(f"[WARN] 导入 smart_selector_v4 失败: {type(e).__name__}: {e}", file=sys.stderr)
try:
    from ensemble import EnsembleRecommender3D
except Exception as e:
    EnsembleRecommender3D = None
    print(f"[WARN] 导入 ensemble 失败: {type(e).__name__}: {e}", file=sys.stderr)


def _norm_bets(items) -> List[Dict]:
    """把 (b,s,g) 三元组或含 num 的 dict 统一成含 b/s/g 的 dict。"""
    out = []
    for it in items or []:
        if isinstance(it, dict):
            num = it.get('num')
            if isinstance(num, (tuple, list)) and len(num) >= 3:
                out.append({'b': num[0], 's': num[1], 'g': num[2]})
            elif all(k in it for k in ('b', 's', 'g')):
                out.append({'b': it['b'], 's': it['s'], 'g': it['g']})
        elif isinstance(it, (tuple, list)) and len(it) >= 3:
            out.append({'b': it[0], 's': it[1], 'g': it[2]})
    return out


def make_3d_recommender(mode: str, n: int = 10) -> Callable[[List[Dict]], Dict]:
    """构造 3D/排三 的推荐函数。"""
    def _base(data):
        smart = SmartNumberSelector()
        selected, _ = smart.analyze_and_recommend(data, style='balanced')
        return {'bets': _norm_bets(selected)[:n]}

    def _stat(data):
        if SmartNumberSelectorV4 is None:
            return {'bets': []}
        rec = SmartNumberSelectorV4(style='adaptive').recommend_v4(data, n=n)
        return {'bets': _norm_bets(rec.get('top10') or [])[:n]}

    def _ens(data):
        if EnsembleRecommender3D is None:
            return {'bets': []}
        raw = EnsembleRecommender3D(data, style='adaptive').recommend(n=n)
        return {'bets': _norm_bets(raw.get('bets') or [])[:n]}

    def _rand(data):
        # 无放回随机抽取 n 注三位直选号码，作为公平的随机基线
        picks = random.sample(range(1000), min(n, 1000))
        return {'bets': [{'b': v // 100, 's': (v // 10) % 10, 'g': v % 10} for v in picks]}

    return {'base': _base, 'stat': _stat, 'ensemble': _ens, 'random': _rand}[mode]


NAME_MAP = {'3d': '福彩3D', '35': '排列三'}


def _annotate_3d_stats(res: Dict) -> None:
    """为 3D/排三 回测结果补充相对于理论直选概率的精确双侧二项检验。"""
    if 'error' in res:
        return
    n_tests = int(res.get('total_tests', 0) or 0)
    bets_per_test = int(res.get('bets_per_test', 0) or 0)
    hits = int(res.get('direct_hits', 0) or 0)
    p0 = min(1.0, bets_per_test / 1000.0) if bets_per_test > 0 else 0.0
    res['direct_expected'] = round(n_tests * p0, 2)
    res['direct_p_vs_theory'] = round(binomial_test_two_sided(hits, n_tests, p0), 4)


def run_one(game_code: str, count: int, modes: List[str],
            train: int, test: int, step: int) -> List[Dict]:
    """对单个彩种跑多模式回测，返回结果列表。"""
    if game_code == '3d':
        data = fetch_3d(count)
    else:
        data = fetch_pl3('35', count)

    print(f"[{NAME_MAP[game_code]}] 获取到 {len(data)} 期数据", file=sys.stderr)

    rows = []
    for mode in modes:
        fn = make_3d_recommender(mode, n=10)
        res = backtest_3d(data, fn, train_window=train, test_window=test, step=step)
        _annotate_3d_stats(res)
        res['mode'] = mode
        res['game'] = NAME_MAP[game_code]
        rows.append(res)
        print(f"  · {mode} 完成", file=sys.stderr)
    return rows


def render(rows: List[Dict]) -> str:
    """把回测结果渲染成 Markdown 表格。"""
    def _f(v, nd=4):
        try:
            return f"{float(v):.{nd}f}"
        except (TypeError, ValueError):
            return str(v)

    lines = ["| 模式 | 测试点数 | 每注数 | 直选命中(期望) | 直选vs理论p | 组选命中 | 组选率 | 平均命中位数 | 总投入 | 总奖金 | ROI |",
             "|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|"]
    for r in rows:
        label = r.get('mode', r.get('version', '-'))
        if 'error' in r:
            lines.append(f"| {label} | - | - | 数据量不足：{r['error']} | | | | | | | |")
            continue
        direct_cell = f"{r.get('direct_hits', 0)}({r.get('direct_expected', '-')})"
        p_val = r.get('direct_p_vs_theory')
        p_cell = f"{float(p_val):.4f}" if isinstance(p_val, (int, float)) else '-'
        lines.append(
            f"| {label} | {r.get('total_tests', 0)} | {r.get('bets_per_test', 0)} | "
            f"{direct_cell} | {p_cell} | "
            f"{r.get('group_hits', 0)} | {_f(r.get('group_hit_rate', 0))} | "
            f"{_f(r.get('avg_digit_hits', 0), 3)} | "
            f"{_f(r.get('total_cost', 0), 0)} | {_f(r.get('total_prize', 0), 0)} | {_f(r.get('roi', 0), 3)} |"
        )
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description='福彩3D / 排列三 推荐模式回测对比')
    parser.add_argument('--games', type=str, default='3d,35', help='彩种: 3d,35')
    parser.add_argument('--count', type=int, default=200, help='拉取期数 (默认200)')
    parser.add_argument('--modes', type=str, default='base,stat,ensemble,random',
                        help='对比模式: base,stat,ensemble,random')
    parser.add_argument('--train', type=int, default=100, help='训练窗口 (默认100)')
    parser.add_argument('--test', type=int, default=1, help='每次预测期数 (默认1)')
    parser.add_argument('--step', type=int, default=10, help='滚动步长 (默认10)')
    parser.add_argument('--json', action='store_true', help='输出 JSON 而非 Markdown')
    parser.add_argument('--seed', type=int, default=None,
                        help='随机种子；固定后可复现对比（stat/ensemble 含随机过程）')
    args = parser.parse_args()

    if args.seed is not None:
        random.seed(args.seed)

    aliases = {'3d': '3d', '3D': '3d', '35': '35', 'pl3': '35', 'PL3': '35', '排三': '35', '排列三': '35'}
    codes = []
    for p in args.games.split(','):
        c = aliases.get(p.strip(), p.strip())
        if c in ('3d', '35') and c not in codes:
            codes.append(c)
    codes.sort(key=lambda x: {'3d': 0, '35': 1}[x])
    if not codes:
        parser.error("--games 未包含有效彩种（仅支持: 3d,35）")

    valid_modes = {'base', 'stat', 'ensemble', 'random'}
    modes = []
    for m in (p.strip() for p in args.modes.split(',') if p.strip()):
        if m in valid_modes:
            if m not in modes:
                modes.append(m)
        else:
            print(f"[WARN] 忽略不支持的模式: {m}（仅支持 base/stat/ensemble/random）", file=sys.stderr)
    if not modes:
        parser.error("--modes 未包含有效模式（可选: base,stat,ensemble,random）")

    all_rows = {}
    for code in codes:
        try:
            all_rows[code] = run_one(code, args.count, modes, args.train, args.test, args.step)
        except Exception as e:
            print(f"[{NAME_MAP[code]}] 回测失败：{e}", file=sys.stderr)
            all_rows[code] = []

    if args.json:
        print(json.dumps(all_rows, ensure_ascii=False, indent=2))
        return

    print("## 📈 回测对比报告")
    print(f"- 数据：每彩种最近 {args.count} 期 | 训练窗口 {args.train} | 预测 {args.test} 期 | 步长 {args.step}")
    print("- 成本口径：3D/排三 2 元/注")
    print()
    for code in codes:
        rows = all_rows.get(code) or []
        print(f"### {NAME_MAP[code]}")
        if not rows:
            print("（无有效结果）\n")
            continue
        print(render(rows))
        print()
    print("> ⚠️ 彩票为负期望游戏，ROI 恒为负属正常现象。")
    print("> 3D/排三「直选vs理论p」为双侧精确二项检验（p<0.05 才提示可能偏离纯随机）；")
    print("> 本回测仅用于横向对比模型间的**相对**表现，不构成任何投注建议。")


if __name__ == '__main__':
    try:
        main()
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        os._exit(0)
