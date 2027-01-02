#!/usr/bin/env python3
"""
彩票分析系统回测框架

提供滚动回测（walk-forward backtest）能力，用于量化评估 3D/排三
推荐策略的历史表现。仅使用标准库。
"""

import math
import random
from collections import Counter
from typing import List, Dict, Callable, Tuple, Optional

# ═══════════════════════════════════════════════════════════════
#  奖金近似表（单位：元）
# ═══════════════════════════════════════════════════════════════

# 3D/排三奖金（单注2元）
PRIZE_3D_DIRECT = 1040          # 直选
PRIZE_3D_GROUP3 = 346           # 组三
PRIZE_3D_GROUP6 = 173           # 组六
COST_PER_BET_3D = 2


def _shape_type(digits: Tuple[int, int, int]) -> str:
    """判断 3D 号码形态：豹子/组三/组六。"""
    unique = len(set(digits))
    if unique == 1:
        return 'baozi'
    elif unique == 2:
        return 'zusan'
    return 'zuliu'


def _match_3d_group(actual: Tuple[int, int, int], predicted: Tuple[int, int, int]) -> bool:
    """组选命中：两个号码数字集合相同。"""
    return set(actual) == set(predicted)


def backtest_3d(
    data: List[Dict],
    recommender_fn: Callable[[List[Dict]], Dict],
    train_window: int = 100,
    test_window: int = 10,
    step: int = 1
) -> Dict:
    """
    滚动回测 3D/排三推荐策略。

    数据从新到旧排列（data[0] 为最新），对每一个测试点 t，使用
    data[t+1 : t+train_window+1] 作为训练集（t 之前的 train_window 期），
    预测 data[t] 等接下来若干期。

    统计指标：
    - 直选命中次数/率
    - 组选命中次数/率（豹子按直选计）
    - 平均命中位数（位置相同数字个数）
    - ROI（按单注2元，直选1040元，组三346元，组六173元）

    Args:
        data: 开奖数据列表，每项包含 h, t, u 字段。
        recommender_fn: 推荐函数，接收训练数据，返回包含 'bets' 的 Dict。
            'bets' 为 List[Tuple[int, int, int]] 或 List[Dict]（含 b/s/g 字段）。
        train_window: 训练窗口大小。
        test_window: 每次预测的期数。
        step: 滚动步长。

    Returns:
        回测统计结果字典。
    """
    n = len(data)
    if n < train_window + test_window:
        return {
            'error': '数据量不足以完成回测',
            'data_count': n,
            'train_window': train_window,
            'test_window': test_window,
        }

    total_tests = 0
    direct_hits = 0
    group_hits = 0
    total_digit_hits = 0.0
    total_cost = 0
    total_prize = 0

    # 兼容 recommender_fn 输出格式
    def _extract_bets(rec: Dict) -> List[Tuple[int, int, int]]:
        bets = rec.get('bets', [])
        result = []
        for b in bets:
            if isinstance(b, dict):
                result.append((int(b.get('b', b.get('h', 0))),
                               int(b.get('s', b.get('t', 0))),
                               int(b.get('g', b.get('u', 0)))))
            elif isinstance(b, (list, tuple)) and len(b) >= 3:
                result.append((int(b[0]), int(b[1]), int(b[2])))
        return result

    if train_window <= 0 or test_window <= 0 or step <= 0:
        raise ValueError("train_window, test_window, step 必须均 > 0")

    max_start = n - train_window - test_window
    bets_per_test = 0
    for start in range(0, max_start + 1, step):
        # data 按时间倒序排列：测试期为 [start, start + test_window)，
        # 训练期必须严格更早，即 [start + test_window, start + test_window + train_window)
        train_start = start + test_window
        train_end = train_start + train_window
        train_data = data[train_start:train_end]
        if len(train_data) < train_window:
            continue

        rec = recommender_fn(train_data)
        bets = _extract_bets(rec)
        bets_per_test = len(bets)

        for offset in range(test_window):
            test_idx = start + offset
            if test_idx >= n:
                break
            total_cost += len(bets) * COST_PER_BET_3D
            actual = (data[test_idx]['h'], data[test_idx]['t'], data[test_idx]['u'])
            total_tests += 1

            best_digit_hits = 0
            hit_direct = False
            hit_group = False

            for bet in bets:
                digit_hits = sum(1 for a, p in zip(actual, bet) if a == p)
                best_digit_hits = max(best_digit_hits, digit_hits)
                if actual == bet:
                    hit_direct = True
                if _match_3d_group(actual, bet):
                    hit_group = True

            total_digit_hits += best_digit_hits

            if hit_direct:
                direct_hits += 1
                total_prize += PRIZE_3D_DIRECT
            elif hit_group:
                group_hits += 1
                shape = _shape_type(actual)
                if shape == 'zusan':
                    total_prize += PRIZE_3D_GROUP3
                elif shape == 'zuliu':
                    total_prize += PRIZE_3D_GROUP6

    roi = (total_prize - total_cost) / total_cost if total_cost > 0 else 0.0

    return {
        'game': '3d',
        'total_tests': total_tests,
        'train_window': train_window,
        'test_window': test_window,
        'step': step,
        'bets_per_test': bets_per_test,
        'direct_hits': direct_hits,
        'direct_hit_rate': round(direct_hits / total_tests, 6) if total_tests > 0 else 0.0,
        'group_hits': group_hits,
        'group_hit_rate': round(group_hits / total_tests, 6) if total_tests > 0 else 0.0,
        'avg_digit_hits': round(total_digit_hits / total_tests, 4) if total_tests > 0 else 0.0,
        'total_cost': total_cost,
        'total_prize': total_prize,
        'net_profit': total_prize - total_cost,
        'roi': round(roi, 6),
    }


def _dummy_3d_recommender(data: List[Dict]) -> Dict:
    """3D 示例推荐函数：随机生成10注组六。仅用于测试。"""
    bets = []
    seen = set()
    while len(bets) < 10:
        combo = tuple(sorted(random.sample(range(10), 3)))
        if combo not in seen:
            seen.add(combo)
            bets.append(combo)
    return {'bets': bets}


if __name__ == '__main__':
    # 简单自测：构造伪造数据
    fake_3d = [{'h': (i * 3) % 10, 't': (i * 5) % 10, 'u': (i * 7) % 10} for i in range(130)]
    print('3d backtest:', backtest_3d(fake_3d, _dummy_3d_recommender, train_window=100, test_window=10, step=5))
