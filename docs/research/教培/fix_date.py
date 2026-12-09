# -*- coding: utf-8 -*-
"""公告日期修复：把 5,958 行缺失/脏值日期改成页面上的真实发布日期

问题从哪来
----------
`crawl_gov_v3.date_of()` 只用一条正则 `(20\\d{2})[-/年.]?(\\d{1,2})...` 去扫 url+title，
没加边界，于是 `content_78204758` 里的 `2047` `58` 被当成「2047 年 58 月」——
这就是 `2097-71-01`、`2047-58-01` 这类脏值的来源。5,841 行干脆是空。

为什么必须修
------------
名单的时效是它的卖点之一（「这份白名单是 2026 年的」），日期一脏，这句话就不能说。
评估里「名单 2025 年后占比」只有 74.8%，分母里混着 5,958 条无日期/假日期。

怎么修
------
按 URL 去重后只有 207 个页面，逐个重抓，按可信度依次取：
  ① <meta name="PubDate"> / article:published_time / publishdate
  ② 正文里的「发布时间：」「发布日期：」「成文日期：」
  ③ URL 里的 t20260901_ / /2026/09/01/ / art_...
  ④ 标题里的「2025年」——只到年，不猜月日（写成 YYYY-00-00 会又造一个假值）
取不到就留空并标 `日期来源=缺`，宁可空也不编。

产出
----
就地改写 `信源总表_v6.csv`（备份 `信源总表_v6.bak_date.csv`），新增列 `日期来源`；
另出 `名单_时效_明细.csv` 按市汇总，销售可直接看「哪年的名单」。
"""
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

BASE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(BASE, '信源总表_v6.csv')
BAK = os.path.join(BASE, '信源总表_v6.bak_date.csv')

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0 Safari/537.36')
HEAD = {'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'}

TODAY_Y = 2026
MIN_Y = 2005

META = re.compile(
    r'<meta[^>]+(?:name|property)\s*=\s*["\'](?:PubDate|pubdate|publishdate|publishDate|'
    r'article:published_time|og:release_date|weibo:article:create_at)["\'][^>]*'
    r'content\s*=\s*["\']([^"\']{6,40})', re.I)
TEXT = re.compile(
    r'(?:发布时间|发布日期|成文日期|信息发布时间|发文日期|公开日期|时间)\s*[：:]\s*'
    r'<?[^0-9]{0,12}(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})')
URLP = [
    re.compile(r'[/_]t(20\d{2})(\d{2})(\d{2})[_/.]'),
    re.compile(r'/(20\d{2})/(\d{2})/(\d{2})/'),
    re.compile(r'/(20\d{2})-(\d{2})/(\d{2})/'),
    re.compile(r'art_(20\d{2})(\d{2})(\d{2})'),
    re.compile(r'[/_](20\d{2})(\d{2})(\d{2})[_/.]'),
]


def valid(y, m, d):
    y, m, d = int(y), int(m), int(d)
    if not (MIN_Y <= y <= TODAY_Y and 1 <= m <= 12 and 1 <= d <= 31):
        return ''
    return f'{y:04d}-{m:02d}-{d:02d}'


def from_url(u):
    for p in URLP:
        m = p.search(u)
        if m:
            v = valid(*m.groups())
            if v:
                return v, 'URL'
    return '', ''


def probe(url):
    """返回 (日期, 来源)。任何异常都当取不到，不抛。"""
    try:
        r = requests.get(url, headers=HEAD, timeout=20, allow_redirects=True)
        if r.status_code != 200:
            d, s = from_url(url)
            return d, s or '缺'
        r.encoding = r.apparent_encoding if (r.encoding or '').lower() in ('iso-8859-1', '') else r.encoding
        h = r.text
        for m in META.finditer(h):
            raw = m.group(1)
            mm = re.search(r'(20\d{2})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})', raw)
            if mm:
                v = valid(*mm.groups())
                if v:
                    return v, 'meta'
        m = TEXT.search(h)
        if m:
            v = valid(*m.groups())
            if v:
                return v, '正文'
        # 退一步：正文里第一个「2026年5月28日」
        m = re.search(r'(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日', h)
        if m:
            v = valid(*m.groups())
            if v:
                return v, '正文'
        d, s = from_url(url)
        return d, s or '缺'
    except Exception:
        d, s = from_url(url)
        return d, s or '缺'


def main():
    s = pd.read_csv(SRC, encoding='utf-8-sig', dtype=str).fillna('')
    n0 = len(s)
    v = s['公告日期']
    shape_ok = v.str.fullmatch(r'\d{4}-\d{2}-\d{2}').fillna(False)
    year = pd.to_numeric(v.where(shape_ok).str[:4], errors='coerce')
    bad = (~shape_ok) | (year < MIN_Y) | (year > TODAY_Y)
    print(f'总行 {n0:,}   规范日期 {int(shape_ok.sum()):,}   需修 {int(bad.sum()):,}')

    need_urls = s.loc[bad, '源页面URL'].drop_duplicates()
    print(f'去重后需重抓 {len(need_urls)} 个页面')

    got = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for u, res in zip(need_urls, ex.map(probe, need_urls)):
            got[u] = res
    hit = sum(1 for d, _ in got.values() if d)
    print(f'取到日期 {hit}/{len(need_urls)}')
    from collections import Counter
    print('来源分布', Counter(src for d, src in got.values() if d))

    date_src = pd.Series('页面原有', index=s.index)
    date_src[bad & (v == '')] = '缺'
    date_src[bad & (v != '')] = '脏值待修'

    for i in s.index[bad]:
        u = s.at[i, '源页面URL']
        d, src = got.get(u, ('', '缺'))
        if d:
            s.at[i, '公告日期'] = d
            date_src.at[i] = src
        else:
            # 取不到就给空，并退到标题里的年份，不再留 2047-58-01 这种假值
            s.at[i, '公告日期'] = ''
            m = re.search(r'(20\d{2})\s*年', str(s.at[i, '公告标题']))
            date_src.at[i] = '标题仅年份' if m else '缺'

    s['日期来源'] = date_src

    # 复核
    v2 = s['公告日期']
    ok2 = v2.str.fullmatch(r'\d{4}-\d{2}-\d{2}').fillna(False)
    y2 = pd.to_numeric(v2.where(ok2).str[:4], errors='coerce')
    still = (~ok2) | (y2 < MIN_Y) | (y2 > TODAY_Y)
    print(f'\n修后：有日期 {int(ok2.sum()):,}（{ok2.mean()*100:.1f}%）  仍无/仍坏 {int(still.sum()):,}')
    print('年份分布', y2[ok2].astype(int).value_counts().sort_index().to_dict())

    if not os.path.exists(BAK):
        shutil.copy(SRC, BAK)
        print(f'备份 {os.path.basename(BAK)}')
    s.to_csv(SRC, index=False, encoding='utf-8-sig')
    print(f'写出 {SRC}  {len(s):,} 行 / {len(s.columns)} 列')

    # 按市汇总，销售看「哪年的名单」
    s['_y'] = pd.to_numeric(s['公告日期'].str[:4], errors='coerce')
    s['_k'] = s['市'].str.replace(r'\s+', '', regex=True)
    g = s.groupby('_k').agg(
        名单条数=('信源ID', 'count'),
        有日期条数=('_y', lambda x: int(x.notna().sum())),
        最新公告年=('_y', lambda x: int(x.max()) if x.notna().any() else 0),
        最早公告年=('_y', lambda x: int(x.min()) if x.notna().any() else 0),
        近年条数=('_y', lambda x: int((x >= 2025).sum())),
    ).reset_index().rename(columns={'_k': '市'})
    g['近年占比%'] = (g['近年条数'] / g['名单条数'] * 100).round(1)
    g = g.sort_values('名单条数', ascending=False)
    out = os.path.join(BASE, '名单_时效_明细.csv')
    g.to_csv(out, index=False, encoding='utf-8-sig')
    print(f'写出 {os.path.basename(out)}  {len(g)} 市  2025年后占比 '
          f'{g["近年条数"].sum()/g["名单条数"].sum()*100:.1f}%')


if __name__ == '__main__':
    sys.exit(main())
