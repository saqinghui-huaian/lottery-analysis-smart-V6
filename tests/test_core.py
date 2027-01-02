#!/usr/bin/env python3
"""
lottery-analysis-smart (V1) 离线单元测试（福彩3D / 排列三，仅使用标准库，不联网）。

覆盖：
1. SmartNumberSelector.enforce_gold_silver 五条质量底线约束
2. run_analysis.apply_quality_floor 失衡/空/全无效/全重叠候选校正
3. EnsembleRecommender3D 正常融合与 V4 抛错降级 + degraded_reason 上报
4. parse_sporttery_draws / parse_cwl_draws 控制字符、缺日期、跨年排序、对象块正则回退
5. SmartNumberSelectorV4._quick_backtest_hint 回归（无 TypeError）
6. run_analysis.run_single_game 3d/35 端到端与拒绝不支持的彩种代码 ('85')
7. stats_diagnostics 卡方、游程、Holm-Bonferroni、精确双侧二项检验
8. backtest_3d 无未来数据泄漏、精确成本、无多余调用、run_backtest random 基准与列对齐
"""

import io
import os
import random
import sys
import unittest
from collections import Counter
from contextlib import redirect_stderr
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(ROOT_DIR, 'scripts')
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from smart_selector import SmartNumberSelector
from smart_selector_v4 import SmartNumberSelectorV4
from ensemble import EnsembleRecommender3D
import lottery_analysis
import run_analysis
import run_backtest
import backtest
import stats_diagnostics


def make_mock_3d_data(n: int = 80, seed: int = 42):
    """构造倒序（最新期在前）的 3D/排三 Mock 开奖数据。"""
    rng = random.Random(seed)
    data = []
    for i in range(n):
        period = str(2026200 - i)
        data.append({
            'period': period,
            'date': f'2026-09-{(i % 28) + 1:02d}',
            'h': rng.randint(0, 9),
            't': rng.randint(0, 9),
            'u': rng.randint(0, 9),
        })
    return data


class TestQualityFloor(unittest.TestCase):
    def setUp(self):
        random.seed(42)
        self.data = make_mock_3d_data()
        self.selector = SmartNumberSelector()
        self.ctx = self.selector.compute_context(self.data)

    def _assert_quality_floor(self, items, gold, silver):
        self.assertEqual(len(items), 10, f"应输出10注，实际 {len(items)}")

        combos = [tuple(sorted((it['b'], it['s'], it['g']))) for it in items]
        self.assertEqual(len(set(combos)), 10, f"存在重复组合: {combos}")

        g_key = tuple(sorted(gold))
        s_key = tuple(sorted(silver))
        self.assertIn(g_key, combos, f"金码 {gold} 未出现在清单内")
        self.assertIn(s_key, combos, f"银码 {silver} 未出现在清单内")

        for it in items:
            nums = (it['b'], it['s'], it['g'])
            hz = sum(nums)
            kd = max(nums) - min(nums)
            self.assertTrue(6 <= hz <= 23, f"{nums} 和值越界: {hz}")
            self.assertTrue(3 <= kd <= 8, f"{nums} 跨度越界: {kd}")

        digit_counts = Counter()
        for it in items:
            for d in set((it['b'], it['s'], it['g'])):
                digit_counts[d] += 1
        self.assertEqual(set(digit_counts.keys()), set(range(10)),
                         f"未覆盖0-9全部数字，实际: {sorted(digit_counts.keys())}")
        self.assertLessEqual(max(digit_counts.values()), 5,
                             f"单数字出现超5注: {dict(digit_counts)}")

    def test_enforce_gold_silver_constraints(self):
        bad_selected = [
            {'b': 2, 's': 5, 'g': 8, 'hz': 15, 'kd': 6, 'score': 90.0},
            {'b': 8, 's': 5, 'g': 2, 'hz': 15, 'kd': 6, 'score': 88.0},
            {'b': 2, 's': 4, 'g': 8, 'hz': 14, 'kd': 6, 'score': 86.0},
            {'b': 2, 's': 3, 'g': 8, 'hz': 13, 'kd': 6, 'score': 85.0},
            {'b': 2, 's': 6, 'g': 8, 'hz': 16, 'kd': 6, 'score': 84.0},
            {'b': 2, 's': 7, 'g': 8, 'hz': 17, 'kd': 6, 'score': 83.0},
            {'b': 2, 's': 1, 'g': 8, 'hz': 11, 'kd': 7, 'score': 82.0},
            {'b': 2, 's': 2, 'g': 8, 'hz': 12, 'kd': 6, 'score': 81.0},
            {'b': 1, 's': 4, 'g': 7, 'hz': 12, 'kd': 6, 'score': 80.0},
            {'b': 1, 's': 3, 'g': 6, 'hz': 10, 'kd': 5, 'score': 79.0},
        ]
        gold = (2, 5, 8)
        silver = (1, 4, 7)
        fixed = self.selector.enforce_gold_silver(bad_selected, self.ctx, gold, silver, style='balanced')
        self._assert_quality_floor(fixed, gold, silver)

    def test_apply_quality_floor_for_external_candidates(self):
        candidates = [
            {'b': 2, 's': 5, 'g': 8, 'score': 95.0},
            {'b': 5, 's': 2, 'g': 8, 'score': 94.0},
            {'b': 2, 's': 4, 'g': 8, 'score': 93.0},
            {'b': 2, 's': 3, 'g': 8, 'score': 92.0},
            {'b': 2, 's': 6, 'g': 8, 'score': 91.0},
            {'b': 2, 's': 7, 'g': 8, 'score': 90.0},
            {'b': 2, 's': 1, 'g': 8, 'score': 89.0},
            {'b': 1, 's': 1, 'g': 1, 'score': 88.0},
            {'b': 0, 's': 0, 'g': 1, 'score': 87.0},
            {'b': 1, 's': 4, 'g': 7, 'score': 86.0},
        ]
        res = run_analysis.apply_quality_floor(self.data, candidates, style='balanced')
        self._assert_quality_floor(res['items'], res['gold'], res['silver'])
        self.assertLessEqual(len(set(res['gold']) & set(res['silver'])), 1)

    def test_apply_quality_floor_empty_invalid_and_all_overlap(self):
        for bad_cands in (
            [],
            [{'b': 0, 's': 0, 'g': 0}, {'b': 9, 's': 9, 'g': 9}],
            [{'b': 1, 's': 4, 'g': 8}, {'b': 1, 's': 4, 'g': 7}, {'b': 1, 's': 4, 'g': 6}],
        ):
            res = run_analysis.apply_quality_floor(self.data, bad_cands, style='balanced')
            self._assert_quality_floor(res['items'], res['gold'], res['silver'])
            self.assertNotEqual(tuple(sorted(res['gold'])), tuple(sorted(res['silver'])))
            self.assertLessEqual(len(set(res['gold']) & set(res['silver'])), 1)


class TestEnsembleAndParser(unittest.TestCase):
    def setUp(self):
        random.seed(123)
        self.data_3d = make_mock_3d_data()

    def test_ensemble_3d_v3_plus_v4(self):
        ens = EnsembleRecommender3D(self.data_3d, style='balanced')
        res = ens.recommend(n=10)
        self.assertEqual(res['sources'], ['base', 'stat'])
        self.assertIsNone(res['degraded_reason'])
        self.assertEqual(len(res['bets']), 10)

    def test_ensemble_3d_degrades_with_reason(self):
        ens = EnsembleRecommender3D(self.data_3d, style='balanced')

        class BrokenV4:
            def recommend_v4(self, *args, **kwargs):
                raise RuntimeError("boom-3d")

        ens.v4_selector = BrokenV4()
        stderr_buf = io.StringIO()
        with redirect_stderr(stderr_buf):
            res = ens.recommend(n=10)

        self.assertEqual(res['sources'], ['base'])
        self.assertIn('RuntimeError: boom-3d', res['degraded_reason'])
        self.assertIn('boom-3d', stderr_buf.getvalue())
        self.assertEqual(len(res['bets']), 10)

    def test_report_format_handles_invalid_period(self):
        bad_3d = list(self.data_3d)
        bad_3d[0] = dict(bad_3d[0], period='N/A')
        smart = SmartNumberSelector()
        ctx = run_analysis.compute_analysis_context(bad_3d, smart)
        selected, _ = smart.analyze_and_recommend(bad_3d, style='balanced')
        report_3d = run_analysis.format_3d_report(
            bad_3d, '福彩3D', (selected, ctx), ctx, ((1, 4, 7), (2, 5, 8))
        )
        self.assertIn('**待开：???期**', report_3d)

    def test_parse_sporttery_handles_missing_date_and_control_chars(self):
        raw = (
            '{"value":{"list":['
            '{"lotteryDrawNum":"27001","lotteryDrawResult":"1 2 3","lotteryDrawTime":"2027-01-01"},'
            '{"lotteryDrawNum":"26351","lotteryDrawResult":"4 5 6\x0b"},'
            '{"lotteryDrawNum":"26350","lotteryDrawResult":"7 8 9","lotteryDrawTime":"2026-12-30"}'
            ']}}'
        )
        rows = lottery_analysis.parse_sporttery_draws(raw, expected_len=3)
        self.assertEqual([r['period'] for r in rows], ['27001', '26351', '26350'])
        self.assertEqual(rows[1]['date'], '')
        self.assertEqual(rows[2]['date'], '2026-12-30')

        rows_sorted = sorted(rows, key=lottery_analysis._period_sort_key, reverse=True)
        self.assertEqual([r['period'] for r in rows_sorted], ['27001', '26351', '26350'])

    def test_parse_sporttery_regex_fallback_does_not_misalign(self):
        broken_raw = (
            'GARBAGE{"lotteryDrawNum":"27001","lotteryDrawResult":"1 2 3","lotteryDrawTime":"2027-01-01"} '
            '{"lotteryDrawNum":"26150","lotteryDrawResult":"4 5 6"} '
            '{"lotteryDrawNum":"26149","lotteryDrawResult":"7 8 9","lotteryDrawTime":"2026-12-28"}TAIL'
        )
        rows = lottery_analysis.parse_sporttery_draws(broken_raw, expected_len=3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]['date'], '')
        self.assertEqual(rows[2]['date'], '2026-12-28')
        self.assertEqual((rows[0]['h'], rows[0]['t'], rows[0]['u']), (1, 2, 3))

    def test_parse_cwl_handles_control_chars_and_missing_date(self):
        raw = (
            '{"result":['
            '{"code":"2026350","red":"1,2,3\x07","date":"2026-12-30(三)"},'
            '{"code":"2026349","red":"4,5,6"},'
            '{"code":"2026348","red":"7,8,9","date":"2026-12-28(一)"}'
            ']}'
        )
        rows = lottery_analysis.parse_cwl_draws(raw)
        self.assertEqual([r['period'] for r in rows], ['2026350', '2026349', '2026348'])
        self.assertEqual(rows[0]['date'], '2026-12-30')
        self.assertEqual(rows[1]['date'], '')
        self.assertEqual(rows[2]['date'], '2026-12-28')

    def test_v4_quick_backtest_hint_no_typeerror(self):
        random.seed(7)
        data = make_mock_3d_data(n=65, seed=7)
        sel = SmartNumberSelectorV4(style='balanced')
        stderr_buf = io.StringIO()
        with redirect_stderr(stderr_buf):
            hint = sel._quick_backtest_hint(data, sel.compute_context(data), style='balanced')
        self.assertIn('组选命中', hint)
        self.assertNotIn('TypeError', stderr_buf.getvalue())

    def test_run_single_game_end_to_end_and_rejects_dlt(self):
        random.seed(42)
        d3 = make_mock_3d_data(n=80, seed=42)
        stderr_buf = io.StringIO()
        with redirect_stderr(stderr_buf), \
             patch.object(run_analysis, 'fetch_3d', return_value=d3), \
             patch.object(run_analysis, 'fetch_pl3', return_value=d3):
            rep_3d, _ = run_analysis.run_single_game('3d', count=80, mode='ensemble')
            rep_pl3, _ = run_analysis.run_single_game('35', count=80, mode='ensemble')
            rep_base, _ = run_analysis.run_single_game('3d', count=80, mode='base')

        stderr_txt = stderr_buf.getvalue()
        self.assertIn('模式=ensemble 来源=base+stat', stderr_txt)
        self.assertNotIn('已降级', stderr_txt)

        # base 与 ensemble 必须保持完全统一的固定样式（两注金银码 + 完整分析逻辑）
        for rep in (rep_3d, rep_pl3, rep_base):
            self.assertRegex(rep, r'\*\*🥇 金码：\d{3} / \d{3}\*\*')
            self.assertRegex(rep, r'\*\*🥈 银码：\d{3} / \d{3}\*\*')
            self.assertIn('**分析逻辑：**', rep)
            self.assertNotIn('**分析逻辑（', rep)
            self.assertIn('- 遗漏回补：', rep)
            self.assertIn('- 和尾遗漏：', rep)
            self.assertIn('- 跨度遗漏：', rep)
            self.assertIn('- 热号支撑：', rep)
            self.assertIn('- 形态统计：', rep)
            self.assertIn('- 奇偶分布：', rep)
            self.assertNotIn('随机性检验', rep)
            self.assertNotIn('???', rep)

        with self.assertRaises(ValueError):
            run_analysis.run_single_game('85', count=80, mode='ensemble')


class TestStatsAndBacktest(unittest.TestCase):
    def test_chi2_sf_matches_standard_critical_values(self):
        self.assertAlmostEqual(stats_diagnostics.chi2_sf(3.8415, 1), 0.05, delta=0.001)
        self.assertAlmostEqual(stats_diagnostics.chi2_sf(16.9190, 9), 0.05, delta=0.001)

    def test_diagnose_3d_detects_extreme_bias(self):
        biased = [{'period': str(2026100 - i), 'date': '2026-10-01', 'h': 0, 't': 0, 'u': 0}
                  for i in range(60)]
        diag = stats_diagnostics.diagnose_3d(biased)
        self.assertTrue(diag['any_significant'])
        self.assertLess(diag['digit_gof']['p_value'], 1e-6)
        self.assertLess(diag['shape_gof']['p_value'], 1e-6)

    def test_runs_test_detects_alternating_and_clustered(self):
        alt = [i % 2 for i in range(40)]
        clu = [0] * 20 + [1] * 20
        self.assertTrue(stats_diagnostics.runs_test(alt)['is_significant'])
        self.assertTrue(stats_diagnostics.runs_test(clu)['is_significant'])

    def test_holm_bonferroni_controls_multiple_testing(self):
        res = stats_diagnostics.holm_bonferroni([('a', 0.01), ('b', 0.03), ('c', 0.04)], alpha=0.05)
        self.assertTrue(res['a'])
        self.assertFalse(res['b'])
        self.assertFalse(res['c'])

    def test_binomial_test_two_sided_exact_values(self):
        self.assertAlmostEqual(stats_diagnostics.binomial_test_two_sided(5, 10, 0.5), 1.0, places=9)
        self.assertAlmostEqual(stats_diagnostics.binomial_test_two_sided(0, 10, 0.5), 2.0 / 1024.0, places=9)
        self.assertGreater(stats_diagnostics.binomial_test_two_sided(1, 100, 0.01), 0.5)
        self.assertLess(stats_diagnostics.binomial_test_two_sided(8, 100, 0.01), 0.001)
        self.assertEqual(stats_diagnostics.binomial_test_two_sided(0, 0, 0.5), 1.0)
        with self.assertRaises(ValueError):
            stats_diagnostics.binomial_test_two_sided(5, 3, 0.5)

    def test_smart_selector_exact_span_mean_and_v1_version(self):
        sel = SmartNumberSelector()
        rep = sel.get_analysis_report(make_mock_3d_data(n=30, seed=3), style='balanced')
        self.assertEqual(rep['version'], 'V1 (v3)')
        self.assertAlmostEqual(rep['statistics']['theoretical_span_mean'], 4.95, places=4)

    def test_locked_full_report_contract(self):
        from datetime import datetime
        random.seed(42)
        d3 = make_mock_3d_data(n=80, seed=42)
        pl3 = make_mock_3d_data(n=80, seed=99)
        with patch.object(run_analysis, 'fetch_3d', return_value=d3), \
             patch.object(run_analysis, 'fetch_pl3', return_value=pl3):
            r3, _ = run_analysis.run_single_game('3d', count=80, mode='ensemble')
            r35, _ = run_analysis.run_single_game('35', count=80, mode='ensemble')

        fixed_now = datetime(2027, 1, 2, 17, 40, 5)
        full = run_analysis.format_full_report(
            [r3, r35], {'3d': d3, '35': pl3}, ['3d', '35'],
            {'3d': '福彩3D', '35': '排列三'}, requested_count=80, now=fixed_now,
        )
        lines = full.splitlines()
        # 锁定头部 5 行
        self.assertEqual(lines[0], '分析完成，基于80期数据，多策略评分推荐如下：')
        self.assertEqual(lines[1], '---')
        self.assertEqual(lines[2], '## 🎰 金码银码推荐 & 10注精选')
        self.assertRegex(lines[3], r'^\*\*2027-01-02 17:40 \| 福彩3D .+期 \| 排列三 .+期\*\*$')
        self.assertEqual(lines[4], '---')
        # 锁定末尾 9 行
        self.assertEqual(lines[-9], '---')
        self.assertEqual(lines[-8], '> ⚠️ 仅供参考，请理性投注！')
        self.assertRegex(lines[-7], r'^> 数据来源：官方API .+\(各80期\) \| .+\(各80期\)，智能选号系统V1$')
        self.assertEqual(lines[-6], '> ')
        self.assertEqual(lines[-5], '> 📊 选号说明：基于贝叶斯+指数衰减+复隔中+多策略共识的智能选号')
        self.assertEqual(lines[-4], '> - 3D/排三口径：和值7-20（占83.2%）、跨度4-7（占56.4%）、组六（占72%）')
        self.assertEqual(lines[-3], '> - 3D/排三口径：奇偶1:2或2:1（各37.5%）、大小1:2或2:1（各37.5%）')
        self.assertEqual(lines[-2], '> - 命中率与随机选号相同，分析只提高选号质量，不预测未来')
        self.assertEqual(lines[-1], '> ⏱️ 生成时间：2027-01-02 17:40:05（脚本实时生成，非缓存）')
        # 锁定每个彩种 10 行表格 + 必填分析逻辑
        self.assertEqual(len([ln for ln in lines if ln.startswith('| ') and ln[2].isdigit()]), 20)
        self.assertEqual(full.count('**分析逻辑：**'), 2)
        self.assertEqual(full.count('- 遗漏回补：'), 2)
        self.assertEqual(full.count('- 和尾遗漏：'), 2)
        self.assertEqual(full.count('- 跨度遗漏：'), 2)
        self.assertEqual(full.count('- 热号支撑：'), 2)
        self.assertEqual(full.count('- 形态统计：'), 2)
        self.assertEqual(full.count('- 奇偶分布：'), 2)
        self.assertNotIn('**分析逻辑（', full)
        self.assertNotIn('随机性检验', full)
        self.assertNotIn('智能选号系统V5', full)
        self.assertNotIn('智能选号系统V6', full)

    def test_backtest_3d_no_leakage_exact_cost_and_no_extra_call(self):
        data = make_mock_3d_data(n=30, seed=5)
        calls = []

        def fake_rec(train_data):
            calls.append([int(d['period']) for d in train_data])
            return {'bets': [(1, 2, 3), (4, 5, 6)]}

        res = backtest.backtest_3d(data, fake_rec, train_window=10, test_window=3, step=5)
        max_start = 30 - 10 - 3
        starts = list(range(0, max_start + 1, 5))
        self.assertEqual(len(calls), len(starts))
        for start, train_periods in zip(starts, calls):
            test_periods = [int(data[start + o]['period']) for o in range(3)]
            self.assertTrue(set(train_periods).isdisjoint(test_periods))
            self.assertLess(max(train_periods), min(test_periods))

        self.assertEqual(res['bets_per_test'], 2)
        self.assertEqual(res['total_tests'], len(starts) * 3)
        self.assertEqual(res['total_cost'], res['total_tests'] * 2 * 2)

        with self.assertRaises(ValueError):
            backtest.backtest_3d(data, fake_rec, train_window=10, test_window=1, step=0)

    def test_run_backtest_error_row_and_random_baseline(self):
        err_md = run_backtest.render([{'mode': 'base', 'error': '数据不足'}])
        err_lines = err_md.splitlines()
        self.assertEqual(err_lines[0].count('|'), err_lines[2].count('|'))

        random.seed(99)
        d3 = make_mock_3d_data(n=40, seed=9)
        rec3 = run_backtest.make_3d_recommender('random', n=10)
        res3 = backtest.backtest_3d(d3, rec3, train_window=20, test_window=1, step=2)
        run_backtest._annotate_3d_stats(res3)
        self.assertIn('direct_expected', res3)
        self.assertIn('direct_p_vs_theory', res3)
        self.assertTrue(0.0 <= res3['direct_p_vs_theory'] <= 1.0)
        md3 = run_backtest.render([dict(res3, mode='random')])
        self.assertIn('直选vs理论p', md3)
        lines3 = md3.splitlines()
        self.assertEqual(lines3[0].count('|'), lines3[2].count('|'))


if __name__ == '__main__':
    unittest.main()
