# -*- coding: utf-8 -*-
"""给主体库补两条「时效证据」，并落一个诚实的死亡标记

补什么
------
① `名单最新公告日期` / `名单距今月数`
   现在 v8 只有「名单条数」和「名单属性」，销售话术里那句「贵校在 2026 年白名单上」
   其实拿不出日期。名单层 12,818 条修完日期后 95.4% 有真实发布日，
   按 信用代码 折到主体上，一个主体就知道「最近一次被政府公示是哪年」。

② `死亡标记` + `死亡依据`
   上游工商快照 100% 是「存续」，死户全都留在了首呼池里。能拿到的死亡证据只有三处：
     - 教育宝风险清单 v4：工商已注销/吊销/撤销/歇业，但平台页面仍在营（554 条）
     - 名单属性：政府公告里明确写「终止办学/注销/吊销」（316 条名单记录）
     - 教育宝自身经营状态字段：注销/吊销/撤销/歇业
   三处取并集，标 `是` 并写明依据；没有证据的一律标 `否`，不猜「疑似」。

为什么不做「疑似」档
--------------------
「疑似」在销售手里就等于「照打」，既不加分也不减损，只会让字段看起来有用。
要么有证据（是），要么没证据（否）。

产出
----
就地更新 `教培_全口径主体库_v8.csv`（备份 `.bak_fresh.csv`），新增 4 列；
另出 `死亡标记_清单.csv`，供逐条抽查。
"""
import os
import shutil

import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
V8 = os.path.join(BASE, '教培_全口径主体库_v8.csv')
BAK = os.path.join(BASE, '教培_全口径主体库_v8.bak_fresh.csv')
SRC = os.path.join(BASE, '信源总表_v6.csv')
CROSS = os.path.join(BASE, '交叉验证_v6.csv')
RISK = (r'C:\Users\Lenovo\Desktop\edu\data\jiaoyubao\export-cn-20261205'
        r'\风险清单v4_主体已注销但机构在营.csv')

DEAD_WORDS = '注销|吊销|撤销|歇业|停业|清算|迁出'


def main():
    print('== 1. 名单日期折到主体 ==')
    s = pd.read_csv(SRC, encoding='utf-8-sig', dtype=str).fillna('')
    s['_y'] = pd.to_numeric(s['公告日期'].str[:4], errors='coerce')
    c = pd.read_csv(CROSS, encoding='utf-8-sig', dtype=str).fillna('')
    m = c.merge(s[['信源ID', '公告日期', '_y', '名单属性']], on='信源ID', how='left')
    m = m[m['工商信用代码'] != ''].copy()
    m['_cd'] = m['工商信用代码'].str.strip().str.upper()
    m['_d'] = pd.to_datetime(m['公告日期'], errors='coerce')
    g = m.groupby('_cd').agg(
        名单最新公告日期=('_d', lambda x: x.max().strftime('%Y-%m-%d') if x.notna().any() else ''),
        名单_年=('_y', 'max'),
        名单条数核对=('信源ID', 'nunique'),
    ).reset_index().rename(columns={'_cd': '统一社会信用代码'})
    print(f'   折到 {len(g):,} 个信用代码（其中有日期 {int((g["名单最新公告日期"] != "").sum()):,}）')

    print('== 2. 死亡证据 ==')
    dead = {}

    try:
        r = pd.read_csv(RISK, encoding='utf-8-sig', dtype=str).fillna('')
        r['_cd'] = r['统一社会信用代码'].str.strip().str.upper()
        r = r[(r['_cd'] != '') & r['经营状态'].str.contains(DEAD_WORDS, na=False)]
        for cd, st in zip(r['_cd'], r['经营状态']):
            dead.setdefault(cd, f'工商{st}（教育宝风险清单 v4）')
        print(f'   风险清单死户 {r["_cd"].nunique():,}')
    except FileNotFoundError:
        print('   风险清单缺失，跳过')

    # 名单公告里明确终止的
    term = s[s['名单属性'].str.contains('终止|注销|吊销|停办', na=False)]
    tmap = (c[c['工商信用代码'] != '']
            .merge(term[['信源ID', '名单属性']], on='信源ID', how='inner'))
    tmap['_cd'] = tmap['工商信用代码'].str.strip().str.upper()
    for cd in set(tmap['_cd']) - {''}:
        dead.setdefault(cd, '政府公告：终止办学/注销')
    print(f'   名单终止 {tmap["_cd"].nunique():,}')

    print('== 3. 并入 v8 ==')
    if not os.path.exists(BAK):
        shutil.copy(V8, BAK)
        print(f'   备份 {os.path.basename(BAK)}')
    d = pd.read_csv(V8, dtype=str, low_memory=False).fillna('')
    d['_cd'] = d['统一社会信用代码'].str.strip().str.upper()

    d = d.merge(g, on='统一社会信用代码', how='left')
    d['名单最新公告日期'] = d['名单最新公告日期'].fillna('')
    d['名单_年'] = pd.to_numeric(d['名单_年'], errors='coerce')
    _dt = pd.to_datetime(d['名单最新公告日期'], errors='coerce')
    d['名单距今月数'] = [
        int(round((pd.Timestamp('2026-12-09') - v).days / 30.44)) if pd.notna(v) else ''
        for v in _dt
    ]
    d['名单距今月数'] = d['名单距今月数'].astype(str).str.replace(r'\.0$', '', regex=True)
    d['名单条数核对'] = d['名单条数核对'].fillna('').astype(str).str.replace(r'\.0$', '', regex=True)

    # 教育宝自身的注销状态也算一条证据
    eb = d['教育宝经营状态'].str.contains(DEAD_WORDS, na=False)
    d['死亡标记'] = '否'
    d['死亡依据'] = ''
    d.loc[eb, '死亡标记'] = '是'
    d.loc[eb, '死亡依据'] = '工商' + d.loc[eb, '教育宝经营状态'] + '（教育宝经营状态）'
    hit = d['_cd'].isin(dead)
    d.loc[hit, '死亡标记'] = '是'
    d.loc[hit, '死亡依据'] = d.loc[hit, '_cd'].map(dead)
    # 名单终止的证据优先于教育宝
    pri = d['死亡依据'].str.startswith('政府公告', na=False)
    d.loc[pri, '死亡依据'] = '政府公告：终止办学/注销'

    n_dead = int((d['死亡标记'] == '是').sum())
    print(f'   死亡标记=是 {n_dead:,}（{n_dead / len(d) * 100:.2f}%）')
    print('   依据分布', d.loc[d['死亡标记'] == '是', '死亡依据'].value_counts().head(6).to_dict())
    print(f'   名单最新公告日期 非空 {int((d["名单最新公告日期"] != "").sum()):,}')
    print(f'   其中 2025 年后 {int((d["名单_年"] >= 2025).sum()):,}')

    d = d.drop(columns=['_cd'])
    d.to_csv(V8, index=False, encoding='utf-8-sig')
    print(f'写出 {V8}  {len(d):,} 行 / {len(d.columns)} 列')

    x = d[d['死亡标记'] == '是'][['主体名称', '统一社会信用代码', '市', '主号', '死亡依据', '证照证据']]
    x.to_csv(os.path.join(BASE, '死亡标记_清单.csv'), index=False, encoding='utf-8-sig')
    print(f'写出 死亡标记_清单.csv  {len(x):,} 行；其中有号 {int((x["主号"] != "").sum()):,}')


if __name__ == '__main__':
    main()
