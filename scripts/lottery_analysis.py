#!/usr/bin/env python3
"""
Lottery draw data fetcher (sporttery.cn & cwl.gov.cn official APIs via curl).
Supports: 排列三 (gameNo=35), 福彩3D (cwl.gov.cn).

PITFALLS (verified 2026-07-07):
- Both APIs MUST use curl (subprocess) — urllib gets 403 from sporttery and
  infinite 302 from cwl.gov.cn.
- cwl.gov.cn / sporttery.cn JSON may contain literal control chars — sanitize
  control chars before json.loads(), and fall back to per-object regex parsing
  (never independent global regex lists that can silently misalign fields).
- cwl.gov.cn: issueCount MUST be EMPTY! issueCount=100 returns 404!
- sporttery.cn: Use mobile UA + mobile Referer to bypass WAF reliably.
- Cross-year continuity: do NOT discard previous-year draws in January;
  sort numerically by period descending so YYnnn rolls across years cleanly.
- cwl.gov.cn: Cookie required (2-step flow) using an isolated temp cookie file.
"""

import json
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime

GAME_NAMES = {
    '35': '排列三',
    '3d': '福彩3D',
    '3D': '福彩3D',
}

# Mobile UA — bypasses sporttery.cn WAF (verified 2026-06-27)
MOBILE_UA = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36'
DESKTOP_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'

_CONTROL_CHAR_RE = re.compile(r'[\x00-\x1f\x7f]')


def _sanitize_json_text(raw):
    """移除 JSON 文本中的非法控制字符，避免 json.loads() 崩溃。"""
    return _CONTROL_CHAR_RE.sub('', raw or '')


def _period_sort_key(item):
    """按期号数值降序排序（非纯数字期号回退到字符串排序）。"""
    p = str(item.get('period', ''))
    return (1, int(p), p) if p.isdigit() else (0, 0, p)


def _fetch_sporttery_page(game_no, page):
    """请求 sporttery 历史开奖单页原始文本。"""
    url = (
        f'https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry'
        f'?gameNo={game_no}&provinceId=0&pageSize=100&isVerify=1&pageNo={page}'
    )
    result = subprocess.run([
        'curl', '-s', '-k', '--connect-timeout', '10', '--max-time', '45',
        '--retry', '2', '--retry-delay', '3', url,
        '-H', f'User-Agent: {MOBILE_UA}',
        '-H', 'Accept: application/json',
        '-H', 'Referer: https://m.lottery.gov.cn/',
    ], capture_output=True, text=True, timeout=70)
    if result.returncode != 0:
        raise RuntimeError(
            f"sporttery.cn curl 失败 (gameNo={game_no}, page={page}, code={result.returncode}): "
            f"{(result.stderr or '').strip()[:200]}"
        )
    return result.stdout


def parse_sporttery_draws(raw, expected_len=3):
    """解析 sporttery 返回的 JSON/文本为排列三开奖记录列表。

    优先清洗控制字符后走 json.loads，保证 period/result/date 严格对应；
    若响应非合法 JSON，回退为按对象块逐条正则提取，避免跨记录错位。
    """
    records = []
    cleaned = _sanitize_json_text(raw)

    parsed_items = None
    try:
        payload = json.loads(cleaned)
        if isinstance(payload, dict):
            value = payload.get('value')
            if isinstance(value, dict) and isinstance(value.get('list'), list):
                parsed_items = value['list']
    except (json.JSONDecodeError, TypeError, ValueError):
        parsed_items = None

    def _build_record(period, draw_result, draw_time):
        if not period or not draw_result:
            return None
        parts = str(draw_result).split()
        if len(parts) < expected_len:
            return None
        try:
            ns = [int(x) for x in parts[:expected_len]]
        except ValueError:
            return None
        date_str = str(draw_time or '')[:10]
        return {
            'period': str(period),
            'date': date_str,
            'h': ns[0], 't': ns[1], 'u': ns[2],
            'sum': sum(ns[:3]),
        }

    if parsed_items is not None:
        for obj in parsed_items:
            if not isinstance(obj, dict):
                continue
            rec = _build_record(
                obj.get('lotteryDrawNum'),
                obj.get('lotteryDrawResult'),
                obj.get('lotteryDrawTime'),
            )
            if rec:
                records.append(rec)
        return records

    # Fallback：按单个 JSON 对象块提取，避免全局独立 regex 导致字段错位
    num_pattern = r'"lotteryDrawResult"\s*:\s*"(' + r'\s+'.join([r'\d+'] * expected_len) + r')"'
    for block in re.findall(r'\{[^{}]*"lotteryDrawNum"[^{}]*\}', cleaned):
        m_p = re.search(r'"lotteryDrawNum"\s*:\s*"(\d+)"', block)
        m_n = re.search(num_pattern, block)
        m_d = re.search(r'"lotteryDrawTime"\s*:\s*"(\d{4}-\d{2}-\d{2})"', block)
        if m_p and m_n:
            rec = _build_record(m_p.group(1), m_n.group(1), m_d.group(1) if m_d else '')
            if rec:
                records.append(rec)
    return records


def parse_cwl_draws(raw):
    """解析 cwl.gov.cn 福彩3D 返回的 JSON/文本为开奖记录列表。

    优先清洗控制字符后走 json.loads，保证 code/red/date 严格对应；
    若 JSON 损坏则按对象块逐条正则提取。
    """
    records = []
    cleaned = _sanitize_json_text(raw)

    parsed_items = None
    try:
        payload = json.loads(cleaned)
        if isinstance(payload, dict) and isinstance(payload.get('result'), list):
            parsed_items = payload['result']
    except (json.JSONDecodeError, TypeError, ValueError):
        parsed_items = None

    def _build_record(code, red, date_val):
        if not code or not red:
            return None
        parts = [p.strip() for p in str(red).split(',') if p.strip()]
        if len(parts) < 3:
            return None
        try:
            ns = [int(x) for x in parts[:3]]
        except ValueError:
            return None
        return {
            'period': str(code),
            'date': str(date_val or '')[:10],
            'h': ns[0], 't': ns[1], 'u': ns[2],
            'sum': sum(ns[:3]),
        }

    if parsed_items is not None:
        for obj in parsed_items:
            if not isinstance(obj, dict):
                continue
            rec = _build_record(obj.get('code'), obj.get('red'), obj.get('date'))
            if rec:
                records.append(rec)
        return records

    for block in re.findall(r'\{[^{}]*"code"[^{}]*\}', cleaned):
        m_c = re.search(r'"code"\s*:\s*"(\d+)"', block)
        m_r = re.search(r'"red"\s*:\s*"(\d+,\d+,\d+)"', block)
        m_d = re.search(r'"date"\s*:\s*"([^"]+)"', block)
        if m_c and m_r:
            rec = _build_record(m_c.group(1), m_r.group(1), m_d.group(1) if m_d else '')
            if rec:
                records.append(rec)
    return records


def fetch_pl3(game_no='35', count=200):
    """Fetch 排列三 from sporttery official API."""
    all_results = []
    seen_periods = set()
    pages_needed = max(1, (count + 99) // 100)

    for page in range(1, pages_needed + 1):
        raw = _fetch_sporttery_page(game_no, page)
        page_records = parse_sporttery_draws(raw, expected_len=3)
        for rec in page_records:
            p = rec['period']
            if p in seen_periods:
                continue
            seen_periods.add(p)
            all_results.append(rec)

        if not page_records:
            break
        if page < pages_needed:
            time.sleep(5)

    if not all_results:
        raise RuntimeError(
            "sporttery.cn returned no 排列三 data — WAF may have blocked the request. "
            "Retry with mobile UA or wait a few seconds."
        )

    all_results.sort(key=_period_sort_key, reverse=True)
    return all_results[:count]


def fetch_3d(count=200):
    """Fetch 福彩3D from cwl.gov.cn official API (requires curl + isolated temp cookies).

    CRITICAL: issueCount must be EMPTY! issueCount=100 returns 404.
    """
    fd, cookie_file = tempfile.mkstemp(prefix='cwl_cookies_', suffix='.txt')
    os.close(fd)

    try:
        # Step 1: GET index page to acquire session cookies
        cookie_res = subprocess.run([
            'curl', '-s', '-c', cookie_file,
            'https://www.cwl.gov.cn/ygkj/wqkjgg/fc3d/',
            '-H', f'User-Agent: {DESKTOP_UA}',
            '-o', os.devnull
        ], timeout=30, check=False)
        if cookie_res.returncode != 0:
            raise RuntimeError(f"cwl.gov.cn 获取 cookie 失败 (code={cookie_res.returncode})")

        all_results = []
        seen_codes = set()
        pages_needed = max(1, (count + 99) // 100)

        for page in range(1, pages_needed + 1):
            # CRITICAL: issueCount= is EMPTY, not "100"!
            url = (
                f'https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice'
                f'?name=3d&issueCount=&issueStart=&issueEnd=&dayStart=&dayEnd='
                f'&pageNo={page}&pageSize=100&systemType=PC'
            )
            result = subprocess.run([
                'curl', '-s', '-b', cookie_file, '-L', '--max-redirs', '5',
                '--connect-timeout', '10', '--max-time', '45', '--retry', '2', '--retry-delay', '2',
                url,
                '-H', f'User-Agent: {DESKTOP_UA}',
                '-H', 'Accept: application/json',
                '-H', 'Referer: https://www.cwl.gov.cn/ygkj/wqkjgg/fc3d/',
            ], capture_output=True, text=True, timeout=70)
            if result.returncode != 0:
                raise RuntimeError(
                    f"cwl.gov.cn curl 失败 (page={page}, code={result.returncode}): "
                    f"{(result.stderr or '').strip()[:200]}"
                )

            raw = result.stdout
            page_records = parse_cwl_draws(raw)
            if page_records:
                for rec in page_records:
                    code = rec['period']
                    if code in seen_codes:
                        continue
                    seen_codes.add(code)
                    all_results.append(rec)
            elif '404' in raw[:200] or 'Not Found' in raw[:200]:
                raise RuntimeError(
                    "cwl.gov.cn returned 404 — check API parameters. "
                    "issueCount must be EMPTY."
                )

            if page < pages_needed:
                time.sleep(3)

        if not all_results:
            raise RuntimeError(
                "cwl.gov.cn returned unparseable data — "
                "no valid draw records parsed. Cookies may have expired, retry."
            )

        all_results.sort(key=_period_sort_key, reverse=True)
        return all_results[:count]
    finally:
        try:
            os.remove(cookie_file)
        except OSError:
            pass


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Lottery data fetcher (福彩3D / 排列三)')
    parser.add_argument('--game', default='35', help='Game: 35=排列三, 3d=福彩3D')
    parser.add_argument('--count', type=int, default=200, help='Number of recent draws')
    args = parser.parse_args()

    name = GAME_NAMES.get(args.game, f'彩票(game={args.game})')
    print(f"正在获取 {name} 近{args.count}期数据...")

    if args.game.lower() == '3d':
        data = fetch_3d(args.count)
    else:
        data = fetch_pl3(args.game, args.count)

    print(f"获取到 {len(data)} 期数据")
    for d in data[:5]:
        print(f"  {d['period']} | {d['h']} {d['t']} {d['u']}")
