#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
从 42 万全口径库里切出「明天就能开打」的第一批 1 万条

为什么不是「A 级按省比例抽」：
  外呼是地面动作，不是抽样调查。按省比例抽，江苏能抽 3,000 条却只有 40 个团队，
  而青海抽不到 100 条、连一个城市都铺不满。真正要的是「每个城市都能开一桌」。
  所以：省额度按 A 级人数分，市内按城市轮转，每城保底 3 条，余数按 A 级人数再分配（最大余数法）。

排序逻辑（同一城市内）：
  等级 A → 有许可证号 → 名单属性为正常经营 → 成立早（老机构更可能是真经营）→ 备号多

排除：
  名单属性含 终止/注销/吊销/停办/撤销 —— 这批已经不能打了，留在库里只会浪费首呼；
  代码可疑≠正常 —— 回查工商前先不拨，避免打到「已吊销但号码还在」的空壳。

产物：外呼_首批1万_v1.csv、外呼_首批配额_城市.csv
"""
import os

import pandas as pd

from recat_v7 import SUB_RULES

BASE = os.path.dirname(os.path.abspath(__file__))
V7 = os.path.join(BASE, '教培_全口径主体库_v9.csv')   # v9：含教育宝通道 + 页面核验列
OUT = os.path.join(BASE, '外呼_首批1万_v1.csv')
QUOTA = os.path.join(BASE, '外呼_首批配额_城市.csv')
N = 10000

DEAD = ('终止', '注销', '吊销', '停办', '撤销', '废止', '不合格')


def label(r):
    tags = []
    if r['证照证据'] == '名单许可证号':
        tags.append('已核准(有证号)')
    elif r['证照证据'] == '政府名单':
        tags.append('政府名单内')
    else:
        tags.append('未验证')
    cat = str(r['细分品类'])
    tags.append(main_cat(r['主体名称'], cat))
    return '+'.join(tags)


def main_cat(name, cat):
    """赛道取「名称里能看出来的那个」——门店招牌写什么，接线员就认什么"""
    for k, kws in SUB_RULES:
        if any(w in str(name) for w in kws):
            return k
    return cat.split('、')[0] if cat else '未细分'


def main():
    d = pd.read_csv(V7, low_memory=False, dtype=str).fillna('')
    print(f'v7 {len(d):,}')

    ok = (d['分层'] == 'A') & (d['主号类型'] == '手机') & (d['代码可疑'] == '正常')
    ok &= ~d['名单属性'].map(lambda x: any(k in str(x) for k in DEAD))
    # 死亡标记是三家证据的并集（政府公告终止 / 教育宝风险清单 / 教育宝经营状态），
    # 比单看名单属性严——名单属性只覆盖「公告里写了终止」，漏掉工商已注销但平台在营的那批
    if '死亡标记' in d.columns:
        ok &= d['死亡标记'] != '是'
    e = d[ok].copy()
    print(f'可打 A 级 {len(e):,}（占全库 {len(e)/len(d):.1%}）')

    # ---- 省额度 ----
    pv = e.groupby('省').size().sort_values(ascending=False)
    raw = pv / pv.sum() * N
    base = raw.astype(int)
    rem = (raw - base).sort_values(ascending=False)
    short = N - base.sum()
    for k in rem.index[:short]:
        base[k] += 1
    print('省额度前 8：', base.sort_values(ascending=False).head(8).to_dict())

    # ---- 市内轮转 ----
    e['_ord'] = (e['等级'].map({'A': 0, 'B': 1}).fillna(2)
                 + e['证照证据'].map({'名单许可证号': 0, '政府名单': 1, '无': 2}).fillna(3)
                 - (e['备号1'] != '').astype(int) * 0.1
                 + pd.to_datetime(e['成立日期'], errors='coerce').rank(pct=True).fillna(1) * 0.5)
    e = e.sort_values(['省', '_ord'])

    picks = []
    for prov, cap in base.items():
        sub = e[e['省'] == prov]
        if not len(sub):
            continue
        # 按城市分组后轮转取：第一轮每城 1 条，第二轮 2 条……
        groups = {c: g.to_dict('records') for c, g in sub.groupby('市')}
        got, rnd = 0, 0
        while got < cap and any(len(g) > rnd for g in groups.values()):
            for c in sorted(groups):
                if got >= cap:
                    break
                if len(groups[c]) > rnd:
                    picks.append(groups[c][rnd])
                    got += 1
            rnd += 1

    out = pd.DataFrame(picks)
    out['排序分'] = out['_ord'].round(3)
    out.insert(0, '顺序号', range(1, len(out) + 1))
    out['话术标签'] = out.apply(label, axis=1)
    out['主赛道'] = [main_cat(n, c) for n, c in zip(out['主体名称'], out['细分品类'])]
    out['拨打建议'] = out['证照证据'].map({
        '名单许可证号': '开场报证号，确认仍在办',
        '政府名单': '报「名单内」，问是否续办',
        '无': '先问是否做培训，勿承诺合规'})
    cols = ['顺序号', '主体名称', '主号', '备号1', '备号2', '省', '市', '区县', '地址',
            '主赛道', '细分品类', '等级', '证照证据', '名单属性', '死亡标记', '名单最新公告日期', '话术标签', '拨打建议', '排序分']
    out = out[[c for c in cols if c in out.columns]]
    out.to_csv(OUT, index=False, encoding='utf-8-sig')
    print(f'\n写出 {OUT} {len(out):,}')

    q = (out.groupby(['省', '市']).size().reset_index(name='配额')
         .sort_values(['省', '配额'], ascending=[True, False]))
    q.to_csv(QUOTA, index=False, encoding='utf-8-sig')
    print(f'写出 {QUOTA}  覆盖 {q["市"].nunique()} 个城市')

    print('\n首批构成：')
    print(out['证照证据'].value_counts().to_string())
    print('\n前 6 行预览：')
    print(out.head(6)[['主体名称', '主号', '市', '细分品类', '证照证据', '话术标签']].to_string(index=False))


if __name__ == '__main__':
    main()
