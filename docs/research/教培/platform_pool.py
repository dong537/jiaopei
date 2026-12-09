# -*- coding: utf-8 -*-
"""
平台在营池：教育宝在库、有门店地址、有电话的机构
==================================================
为什么单独建池而不是塞进 S/A：
  S/A 档的核心是「参保人数」——有员工才有市场部。教育宝新并入的 1.28 万营利主体
  没有参保数据（不在工商年报覆盖里），规模分只能靠注册资本，天花板 49 分，
  全部落 C 档。但它们有更硬的东西：**平台门店地址 + 课程 SKU + 家长成交价**，
  证明是真开着门在招生的，正是本地生活投放的主力客户。
  硬把它们塞进 C 档说「小微主体、朋友圈小额投放」是错的；
  硬加学术性加分去抬 S/A 又会污染主评分体系。
  所以：主评分不动，另开一个池，口径写清楚「平台在营可证、未经参保验证」。

用法： python platform_pool.py
输出：
  平台在营池_v1.csv       每城保底 30 条，按经营证据排序
  平台在营池_分省.csv     省 × 是否有课程内容
"""
import os
import pandas as pd

BASE = "C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/教培_信源扩充v2"


def main():
    use = ["主体名称", "统一社会信用代码", "口径", "省", "市", "区县", "主号", "备号1",
           "主号类型", "分层", "经营状态", "入库通道", "教育宝在库", "教育宝品类",
           "教育宝页面", "门店地址", "实测校区数", "课程数", "课程详情数", "点评数",
           "浏览量", "家长实付中位", "家长实付区间", "实付样本数", "证照证据", "名单条数"]
    d = pd.read_csv(f"{BASE}/教培_全口径主体库_v9.csv", low_memory=False, dtype=str, usecols=use).fillna("")
    print("v8", len(d))

    # 已在首批 5,000 打单名单里的，不重复推
    first = pd.read_csv(f"{BASE}/广告主_首批打单_v1.csv", low_memory=False, dtype=str,
                        usecols=["主号"]).fillna("")
    used = set(first["主号"].str.strip()) - {""}
    print("首批已占用号码", len(used))

    m = d["教育宝在库"].eq("是")
    m &= d["口径"].eq("营利(工商)")
    m &= d["主号"].str.strip() != ""
    m &= d["门店地址"].str.strip() != ""
    m &= ~d["经营状态"].str.contains("注销|吊销|撤销|歇业", na=False)
    p = d[m].copy()
    print(f"教育宝在库 → 营利 + 有号 + 有门店 + 在营: {len(p):,}")

    p = p[~p["主号"].str.strip().isin(used)].copy()
    print(f"剔首批已占号 → {len(p):,}")

    for c in ("实测校区数", "课程数", "课程详情数", "点评数", "浏览量", "实付样本数"):
        p[c] = pd.to_numeric(p[c], errors="coerce").fillna(0).astype(int)
    p["家长实付中位"] = pd.to_numeric(p["家长实付中位"], errors="coerce")

    # 经营证据分：有课程 SKU > 有成交价 > 有门店数 > 有其他
    p["经营证据分"] = (p["课程数"].gt(0) * 40 + p["家长实付中位"].notna() * 30
                   + p["实测校区数"].clip(0, 3) * 8 + p["点评数"].gt(0) * 10)
    p["经营证据"] = [
        "有课程+有成交价" if c > 0 and pd.notna(f) else
        ("有课程上架" if c > 0 else ("有家长成交价" if pd.notna(f) else "仅平台收录"))
        for c, f in zip(p["课程数"], p["家长实付中位"])
    ]

    p = p.sort_values(["经营证据分", "实测校区数", "课程数", "市"],
                      ascending=[False, False, False, True])

    # 每城保底：先各城取前 3，再按分数回填到 8,000
    head, cnt = [], {}
    for _, r in p.iterrows():
        if cnt.get(r["市"], 0) < 3:
            head.append(r)
            cnt[r["市"]] = cnt.get(r["市"], 0) + 1
    got = {x.name for x in head}
    for _, r in p.iterrows():
        if len(head) >= 8000:
            break
        if r.name not in got:
            head.append(r)
    o = pd.DataFrame(head)
    o["顺序号"] = range(1, len(o) + 1)

    cols = ["顺序号", "主体名称", "主号", "主号类型", "备号1", "省", "市", "区县",
            "门店地址", "教育宝品类", "实测校区数", "课程数", "点评数", "家长实付中位",
            "家长实付区间", "经营证据", "经营证据分", "证照证据", "名单条数",
            "教育宝页面", "统一社会信用代码", "入库通道"]
    o[cols].to_csv(f"{BASE}/平台在营池_v1.csv", index=False, encoding="utf-8-sig")
    print(f"\n→ 平台在营池_v1.csv {len(o):,} 条 / {o['市'].nunique()} 市")
    print("经营证据:", o["经营证据"].value_counts().to_dict())
    print("品类 top10:", o["教育宝品类"].value_counts().head(10).to_dict())

    t = o.pivot_table(index="省", columns="经营证据", values="主体名称", aggfunc="count").fillna(0).astype(int)
    t["合计"] = t.sum(axis=1)
    t = t.sort_values("合计", ascending=False)
    t.to_csv(f"{BASE}/平台在营池_分省.csv", encoding="utf-8-sig", index_label="省")
    print("\n分省 top10\n", t.head(10).to_string())


if __name__ == "__main__":
    main()
