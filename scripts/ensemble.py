#!/usr/bin/env python3
"""
福彩3D / 排列三 集成与风格自适应模块

包含：
- StyleAdaptivePicker：根据近期熵、热号集中度、regime 自动选择风格
- EnsembleRecommender3D：V3/V4 3D/排三选择器 Borda 计数集成
- historical_similarity：历史同态匹配

仅使用标准库，并对 V4 模块进行优雅降级。
"""

import math
import os
import random
import sys
from collections import Counter
from typing import Dict, List, Optional, Tuple

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from smart_selector import SmartNumberSelector

_V4_3D_IMPORT_ERROR: Optional[str] = None
try:
    from smart_selector_v4 import SmartNumberSelectorV4
    _V4_3D_AVAILABLE = True
except Exception as e:
    SmartNumberSelectorV4 = None
    _V4_3D_AVAILABLE = False
    _V4_3D_IMPORT_ERROR = f"{type(e).__name__}: {e}"
    print(f"[WARN] 3D V4 模块不可用，Ensemble 将降级为 V3: {_V4_3D_IMPORT_ERROR}", file=sys.stderr)


# ═══════════════════════════════════════════════════════════════
#  工具函数
# ═══════════════════════════════════════════════════════════════

def _entropy_of(counter: Counter, total: Optional[int] = None) -> float:
    """计算离散分布的香农熵（以 2 为底）。"""
    if total is None:
        total = sum(counter.values())
    if total <= 0:
        return 0.0
    entropy = 0.0
    for v in counter.values():
        if v > 0:
            p = v / total
            entropy -= p * math.log2(p)
    return entropy


def _regime_of(data: List[Dict], window: int = 10) -> str:
    """
    判断近期 regime：
    - hot：近 window 期出现的热号高度集中
    - cold：近 window 期重复度低，新号较多
    - mixed：介于两者之间
    """
    if not data or len(data) < window:
        return 'mixed'
    recent = data[:window]
    all_digits = []
    for d in recent:
        all_digits.extend([d.get('h', d.get('b', 0)),
                           d.get('t', d.get('s', 0)),
                           d.get('u', d.get('g', 0))])
    counter = Counter(all_digits)
    max_freq = max(counter.values())
    distinct = len(counter)
    # 30 个位置，10 个数字；若某个数字出现 >= 6 次认为高度集中
    if max_freq >= 6 or distinct <= 6:
        return 'hot'
    if max_freq <= 2 and distinct >= 9:
        return 'cold'
    return 'mixed'


class StyleAdaptivePicker:
    """
    自适应风格选择器（福彩3D / 排列三）。

    根据近期信息熵、热号集中度、regime 自动选择：
    - conservative（保守，追热号）
    - balanced（均衡）
    - aggressive（激进，追冷号/遗漏）
    """

    def __init__(self, data: List[Dict], game: str = '3d'):
        self.data = data
        self.game = game.lower()

    def _entropy_score(self) -> float:
        """返回近期熵与最大熵的比值，越接近 1 越分散。"""
        if not self.data:
            return 1.0
        window = min(20, len(self.data))
        counter = Counter()
        for d in self.data[:window]:
            counter.update([d.get('h', d.get('b', 0)),
                            d.get('t', d.get('s', 0)),
                            d.get('u', d.get('g', 0))])
        max_entropy = math.log2(10)
        return _entropy_of(counter) / max_entropy if max_entropy > 0 else 1.0

    def _heat_concentration(self) -> float:
        """返回热号集中度，0-1，越大越集中。"""
        if not self.data:
            return 0.5
        window = min(20, len(self.data))
        counter = Counter()
        for d in self.data[:window]:
            counter.update([d.get('h', d.get('b', 0)),
                            d.get('t', d.get('s', 0)),
                            d.get('u', d.get('g', 0))])
        total = sum(counter.values())
        if total <= 0:
            return 0.5
        top3 = sum(v for _, v in counter.most_common(3))
        return top3 / total

    def pick_style(self) -> str:
        """根据近期 entropy、热号集中度、regime 自动选择风格。"""
        entropy_ratio = self._entropy_score()
        heat_ratio = self._heat_concentration()
        regime = _regime_of(self.data, window=10)

        if entropy_ratio < 0.85 and heat_ratio > 0.45 and regime == 'hot':
            return 'conservative'
        if entropy_ratio > 0.93 and heat_ratio < 0.35 and regime == 'cold':
            return 'aggressive'
        return 'balanced'


class EnsembleRecommender3D:
    """
    3D/排三集成推荐器。

    同时加载 V3 与 V4 选择器（如果 V4 存在），独立生成候选后通过 Borda 计数合并，
    输出 top n。若 V4 不存在或运行异常，优雅降级为 V3 并上报原因。
    """

    def __init__(self, data: List[Dict], style: str = 'adaptive'):
        self.data = data
        if style == 'adaptive':
            picker = StyleAdaptivePicker(data, game='3d')
            self.style = picker.pick_style()
        else:
            self.style = style

        self.v3_selector = SmartNumberSelector()
        self.v4_selector = SmartNumberSelectorV4() if _V4_3D_AVAILABLE else None
        self.last_v4_error: Optional[str] = None if self.v4_selector else (_V4_3D_IMPORT_ERROR or "V4 模块不可用")

    def _v3_candidates(self) -> Dict[Tuple[int, int, int], float]:
        """生成 V3 候选及其得分。"""
        ctx = self.v3_selector.compute_context(self.data)
        candidates = self.v3_selector.generate_candidates_v3(self.data, ctx, style=self.style)
        selected = self.v3_selector.select_top10_with_coverage(candidates, ctx, style=self.style)
        scores: Dict[Tuple[int, int, int], float] = {}
        for item in selected:
            combo = (item['b'], item['s'], item['g'])
            scores[combo] = item['score']
        if len(scores) < 5:
            for combo in candidates[:50]:
                sc, _ = self.v3_selector.score_candidate_v3(*combo, ctx, self.style, self.data)
                scores[combo] = scores.get(combo, 0.0) + sc
        return scores

    def _v4_candidates(self) -> Dict[Tuple[int, int, int], float]:
        """生成 V4 候选及其得分（若不可用或异常，记录原因并返回空）。"""
        if not self.v4_selector:
            self.last_v4_error = self.last_v4_error or _V4_3D_IMPORT_ERROR or "V4 模块不可用"
            return {}
        try:
            rec = self.v4_selector.recommend_v4(self.data, n=20, include_group=True)
            items: List[Dict] = []
            if isinstance(rec, dict):
                items = [x for x in (rec.get('top10') or []) if isinstance(x, dict)]
            elif isinstance(rec, (list, tuple)):
                items = [x for x in rec if isinstance(x, dict)]

            scores: Dict[Tuple[int, int, int], float] = {}
            for item in items:
                num = item.get('num')
                if isinstance(num, (tuple, list)) and len(num) >= 3:
                    combo = (int(num[0]), int(num[1]), int(num[2]))
                elif all(k in item for k in ('b', 's', 'g')):
                    combo = (int(item['b']), int(item['s']), int(item['g']))
                else:
                    continue
                try:
                    score = float(item.get('score') or 50.0)
                except (TypeError, ValueError):
                    score = 50.0
                scores[combo] = max(scores.get(combo, 0.0), score)
            self.last_v4_error = None if scores else "V4 未返回有效候选"
            return scores
        except Exception as e:
            self.last_v4_error = f"{type(e).__name__}: {e}"
            print(f"[WARN] 3D V4 候选生成失败，降级为 V3: {self.last_v4_error}", file=sys.stderr)
            return {}

    def recommend(self, n: int = 10) -> Dict:
        """
        集成推荐，返回 top n 注。

        Returns:
            Dict，包含：
            - 'bets': List[Dict]，每项含 b/s/g/score/style/source
            - 'style': 当前风格
            - 'sources': 参与集成的来源列表
            - 'degraded_reason': 若降级为单源，记录原因；否则为 None
        """
        v3_scores = self._v3_candidates()
        v4_scores = self._v4_candidates()

        sources = ['base']
        degraded_reason: Optional[str] = None
        if v4_scores:
            sources.append('stat')
        else:
            degraded_reason = self.last_v4_error or "stat 未返回有效候选"

        all_combos = set(v3_scores.keys()) | set(v4_scores.keys())
        if not all_combos:
            bets = []
            seen = set()
            while len(bets) < n:
                combo = tuple(sorted(random.sample(range(10), 3)))
                if combo not in seen:
                    seen.add(combo)
                    bets.append({'b': combo[0], 's': combo[1], 'g': combo[2],
                                 'score': 0.0, 'style': self.style, 'source': 'fallback'})
            return {'bets': bets, 'style': self.style, 'sources': sources,
                    'degraded_reason': degraded_reason or 'base/stat 均未返回候选'}

        borda: Dict[Tuple[int, int, int], float] = {combo: 0.0 for combo in all_combos}

        def _add_borda(scores: Dict[Tuple[int, int, int], float], weight: float = 1.0):
            sorted_combos = sorted(scores.items(), key=lambda x: -x[1])
            for rank, (combo, _) in enumerate(sorted_combos):
                borda[combo] += weight * max(0, len(sorted_combos) - rank)

        _add_borda(v3_scores, weight=1.0)
        if v4_scores:
            _add_borda(v4_scores, weight=1.0)

        def _normalize(scores: Dict[Tuple[int, int, int], float]) -> Dict[Tuple[int, int, int], float]:
            if not scores:
                return {}
            mx = max(scores.values())
            mn = min(scores.values())
            if mx <= mn:
                return {k: 50.0 for k in scores}
            return {k: (v - mn) / (mx - mn) * 100 for k, v in scores.items()}

        norm_v3 = _normalize(v3_scores)
        norm_v4 = _normalize(v4_scores)

        final_scores: Dict[Tuple[int, int, int], float] = {}
        for combo in all_combos:
            score = borda.get(combo, 0.0)
            if combo in norm_v3:
                score += norm_v3[combo] * 0.2
            if combo in norm_v4:
                score += norm_v4[combo] * 0.2
            final_scores[combo] = score

        top = sorted(final_scores.items(), key=lambda x: -x[1])[:n]
        bets = []
        for combo, score in top:
            src = []
            if combo in v3_scores:
                src.append('base')
            if combo in v4_scores:
                src.append('stat')
            bets.append({'b': combo[0], 's': combo[1], 'g': combo[2],
                         'score': round(score, 2),
                         'style': self.style,
                         'source': '+'.join(src)})

        return {'bets': bets, 'style': self.style, 'sources': sources,
                'degraded_reason': degraded_reason}


def historical_similarity(
    data: List[Dict],
    window: int = 10,
    k: int = 3,
    game: str = '3d'
) -> List[Dict]:
    """
    历史同态匹配（福彩3D / 排列三）。

    用最近 window 期位置数字向量（h/t/u 拼接）与历史所有窗口比较，
    返回最相似的 k 个历史窗口及其后续走势。
    """
    n = len(data)
    if n < window + 2:
        return []

    def _vector(item: Dict) -> Tuple[int, ...]:
        return (item.get('h', item.get('b', 0)),
                item.get('t', item.get('s', 0)),
                item.get('u', item.get('g', 0)))

    def _flatten_window(window_data: List[Dict]) -> List[int]:
        vec = []
        for d in window_data:
            vec.extend(_vector(d))
        return vec

    recent = data[:window]
    recent_vec = _flatten_window(recent)
    dim = len(recent_vec)

    candidates = []
    for start in range(1, n - window):
        hist_window = data[start:start + window]
        hist_vec = _flatten_window(hist_window)
        if len(hist_vec) != dim:
            continue
        dist = sum(abs(a - b) for a, b in zip(recent_vec, hist_vec))
        max_dist = dim * 9
        sim = 1.0 - dist / max_dist if max_dist > 0 else 1.0
        candidates.append((start, sim, hist_window, data[start + window]))

    candidates.sort(key=lambda x: -x[1])
    return [
        {
            'start_idx': start,
            'similarity': round(sim, 4),
            'window': hist_window,
            'next': nxt,
        }
        for start, sim, hist_window, nxt in candidates[:k]
    ]


if __name__ == '__main__':
    fake_3d = [{'h': (i * 3) % 10, 't': (i * 5) % 10, 'u': (i * 7) % 10} for i in range(30)]
    picker = StyleAdaptivePicker(fake_3d, game='3d')
    print('3d style:', picker.pick_style())

    rec3d = EnsembleRecommender3D(fake_3d, style='balanced')
    print('3d ensemble bets:', len(rec3d.recommend(n=10)['bets']))

    sim = historical_similarity(fake_3d, window=5, k=2, game='3d')
    print('historical similarity count:', len(sim))
