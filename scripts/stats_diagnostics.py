#!/usr/bin/env python3
"""
纯标准库统计随机性检验与组合分布诊断模块。

提供纯标准库的数理统计随机性检验工具（福彩3D / 排列三）：
- 卡方拟合优度检验（Chi-Square GOF）及精确上尾 p-value（正则化不完全伽马函数）
- Wald-Wolfowitz 游程检验（Runs Test，检验奇偶/大小时间聚集）
- Holm-Bonferroni 多重检验校正（避免多指标偶然 p<0.05 的假阳性）
- 精确双侧二项检验（用于回测命中数 vs 理论概率检验）
"""

import math
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

# ═══════════════════════════════════════════════════════════════
#  精确理论基准常量（附解析推导）
# ═══════════════════════════════════════════════════════════════

# 3D / 排列三（三位独立均匀 0-9）
D3_SUM_MEAN = 13.5                 # 3 * 4.5
D3_SUM_VAR = 24.75                 # 3 * (10^2 - 1) / 12 = 3 * 8.25
D3_SUM_STD = math.sqrt(D3_SUM_VAR) # ≈ 4.9749
D3_SHAPE_PROBS = (0.72, 0.27, 0.01)  # 组六 / 组三 / 豹子


# ═══════════════════════════════════════════════════════════════
#  特殊函数与假设检验（纯标准库）
# ═══════════════════════════════════════════════════════════════

def _gamma_p_series(a: float, x: float) -> float:
    """下正则化不完全伽马函数 P(a, x) 的幂级数展开（x < a + 1）。"""
    gln = math.lgamma(a)
    ap = a
    term = 1.0 / a
    total = term
    for _ in range(200):
        ap += 1.0
        term *= x / ap
        total += term
        if abs(term) < abs(total) * 1e-12:
            break
    return total * math.exp(-x + a * math.log(x) - gln)


def _gamma_q_cf(a: float, x: float) -> float:
    """上正则化不完全伽马函数 Q(a, x) 的修正 Lentz 连分式（x >= a + 1）。"""
    gln = math.lgamma(a)
    fpmin = 1e-300
    b = x + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / b if abs(b) > fpmin else 1.0 / fpmin
    h = d
    for i in range(1, 201):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-12:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(x: float, df: int) -> float:
    """卡方分布上尾概率 P(X >= x)，即 p-value。"""
    if df <= 0:
        raise ValueError(f"自由度必须 > 0，实际 {df}")
    if x <= 0.0:
        return 1.0
    a = df / 2.0
    half_x = x / 2.0
    if half_x < a + 1.0:
        p = _gamma_p_series(a, half_x)
        return max(0.0, min(1.0, 1.0 - p))
    q = _gamma_q_cf(a, half_x)
    return max(0.0, min(1.0, q))


def chi_square_gof(observed: Sequence[float], expected: Sequence[float],
                   alpha: float = 0.05) -> Dict:
    """卡方拟合优度检验。"""
    if len(observed) != len(expected) or len(observed) < 2:
        raise ValueError("observed 与 expected 长度须一致且 >= 2")
    stat = 0.0
    for obs, exp in zip(observed, expected):
        if exp <= 0:
            raise ValueError(f"期望频数必须 > 0，实际 {exp}")
        diff = obs - exp
        stat += (diff * diff) / exp
    df = len(observed) - 1
    p_val = chi2_sf(stat, df)
    return {
        'chi2': round(stat, 3),
        'df': df,
        'p_value': p_val,
        'is_significant': p_val < alpha,
    }


def runs_test(binary_seq: Sequence[int], alpha: float = 0.05) -> Dict:
    """Wald-Wolfowitz 游程检验（双侧正态近似，适用于 0/1 序列）。"""
    seq = [1 if v else 0 for v in binary_seq]
    n1 = sum(seq)
    n0 = len(seq) - n1
    if n1 == 0 or n0 == 0 or len(seq) < 10:
        return {
            'runs': 1 if seq else 0,
            'expected': None,
            'z': 0.0,
            'p_value': 1.0,
            'is_significant': False,
        }
    runs = 1 + sum(1 for i in range(1, len(seq)) if seq[i] != seq[i - 1])
    total = n0 + n1
    expected = (2.0 * n0 * n1) / total + 1.0
    var = (2.0 * n0 * n1 * (2.0 * n0 * n1 - total)) / (total * total * (total - 1.0))
    if var <= 0:
        return {
            'runs': runs,
            'expected': round(expected, 2),
            'z': 0.0,
            'p_value': 1.0,
            'is_significant': False,
        }
    # 连续性校正（可选，这里使用标准双侧 Z）
    z = (runs - expected) / math.sqrt(var)
    p_val = math.erfc(abs(z) / math.sqrt(2.0))
    return {
        'runs': runs,
        'expected': round(expected, 2),
        'z': round(z, 3),
        'p_value': p_val,
        'is_significant': p_val < alpha,
    }


def holm_bonferroni(tests: List[Tuple[str, float]], alpha: float = 0.05) -> Dict[str, bool]:
    """Holm-Bonferroni 逐步多重检验校正，返回 {检验名: 校正后是否显著}。"""
    m = len(tests)
    if m == 0:
        return {}
    indexed = sorted(tests, key=lambda kv: kv[1])
    results = {name: False for name, _ in tests}
    for rank, (name, p_val) in enumerate(indexed):
        threshold = alpha / (m - rank)
        if p_val < threshold:
            results[name] = True
        else:
            break
    return results


def binomial_test_two_sided(k: int, n: int, p0: float) -> float:
    """精确双侧二项检验 p-value（使用 lgamma 避免大样本阶乘溢出）。"""
    if n <= 0:
        return 1.0
    if k < 0 or k > n:
        raise ValueError(f"k 必须在 [0, {n}] 内，实际 {k}")
    if p0 <= 0.0:
        return 1.0 if k == 0 else 0.0
    if p0 >= 1.0:
        return 1.0 if k == n else 0.0

    log_n_fact = math.lgamma(n + 1)
    log_p = math.log(p0)
    log_q = math.log1p(-p0)

    def _pmf(i: int) -> float:
        lp = log_n_fact - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q
        return math.exp(lp)

    p_obs = _pmf(k)
    tol = p_obs * (1.0 + 1e-12)
    p_val = sum(_pmf(i) for i in range(n + 1) if _pmf(i) <= tol)
    return max(0.0, min(1.0, p_val))


# ═══════════════════════════════════════════════════════════════
#  彩种随机性体检
# ═══════════════════════════════════════════════════════════════

def diagnose_3d(data: List[Dict], alpha: float = 0.05) -> Dict:
    """福彩3D / 排列三随机性体检（data[0] 为最新期）。"""
    n = len(data)
    if n == 0:
        return {'n': 0, 'tests': {}, 'holm': {}, 'any_significant': False}

    # 1. 0-9 总体数字均匀性（共 3*n 个数字位）
    all_digits = Counter()
    pos_counts = {'h': Counter(), 't': Counter(), 'u': Counter()}
    shape_counts = [0, 0, 0]  # 组六 / 组三 / 豹子
    sums = []
    for d in data:
        h, t, u = int(d['h']), int(d['t']), int(d['u'])
        for pos, val in (('h', h), ('t', t), ('u', u)):
            all_digits[val] += 1
            pos_counts[pos][val] += 1
        uniq = len({h, t, u})
        if uniq == 3:
            shape_counts[0] += 1
        elif uniq == 2:
            shape_counts[1] += 1
        else:
            shape_counts[2] += 1
        sums.append(h + t + u)

    digit_gof = chi_square_gof(
        [all_digits[d] for d in range(10)],
        [3.0 * n / 10.0] * 10,
        alpha=alpha,
    )
    pos_gof = {
        pos: chi_square_gof([pos_counts[pos][d] for d in range(10)], [n / 10.0] * 10, alpha=alpha)
        for pos in ('h', 't', 'u')
    }
    shape_gof = chi_square_gof(
        shape_counts,
        [n * p for p in D3_SHAPE_PROBS],
        alpha=alpha,
    )

    # 2. 和值均值 Z-score（vs 理论 13.5）
    sum_mean = sum(sums) / n
    sum_se = D3_SUM_STD / math.sqrt(n)
    sum_z = (sum_mean - D3_SUM_MEAN) / sum_se
    sum_p = math.erfc(abs(sum_z) / math.sqrt(2.0))

    # 3. 时间序列游程检验（按时间正序）
    chrono_sums = list(reversed(sums))
    odd_runs = runs_test([s % 2 for s in chrono_sums], alpha=alpha)
    big_runs = runs_test([1 if s >= 14 else 0 for s in chrono_sums], alpha=alpha)

    tests_for_holm = [
        ('数字均匀', digit_gof['p_value']),
        ('百位均匀', pos_gof['h']['p_value']),
        ('十位均匀', pos_gof['t']['p_value']),
        ('个位均匀', pos_gof['u']['p_value']),
        ('形态比例', shape_gof['p_value']),
        ('和值均值', sum_p),
        ('和值奇偶游程', odd_runs['p_value']),
        ('和值大小游程', big_runs['p_value']),
    ]
    holm = holm_bonferroni(tests_for_holm, alpha=alpha)
    return {
        'n': n,
        'digit_gof': digit_gof,
        'pos_gof': pos_gof,
        'shape_gof': shape_gof,
        'sum_check': {
            'mean': round(sum_mean, 2),
            'theory': D3_SUM_MEAN,
            'z': round(sum_z, 3),
            'p_value': sum_p,
        },
        'odd_runs': odd_runs,
        'big_runs': big_runs,
        'holm': holm,
        'any_significant': any(holm.values()),
    }


def _fmt_p(p_val: float) -> str:
    return '<0.001' if p_val < 0.001 else f'{p_val:.3f}'


def format_3d_diagnostics(diag: Dict) -> List[str]:
    """将 3D/排三 随机性体检格式化为紧凑的 Markdown bullet 列表。"""
    if not diag or diag.get('n', 0) == 0:
        return []
    dg = diag['digit_gof']
    sg = diag['shape_gof']
    sc = diag['sum_check']
    orr = diag['odd_runs']
    brr = diag['big_runs']
    verdict = '存在多重校正后显著偏离（需核查数据源）' if diag['any_significant'] else '未见显著偏离，符合随机波动'
    return [
        f"- 随机性检验（n={diag['n']}）：0-9均匀 χ²={dg['chi2']}(p={_fmt_p(dg['p_value'])})，"
        f"形态 χ²={sg['chi2']}(p={_fmt_p(sg['p_value'])})，和值均值 {sc['mean']}(理论{sc['theory']}, Z={sc['z']})",
        f"- 游程检验：和值奇偶 Z={orr['z']}(p={_fmt_p(orr['p_value'])})，"
        f"大小 Z={brr['z']}(p={_fmt_p(brr['p_value'])})；Holm-Bonferroni 结论：**{verdict}**",
    ]
