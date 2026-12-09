# -*- coding: utf-8 -*-
"""从连锁网络标注里切两张落地名单

1) 加盟_单体高潜_v1.csv —— 单体单店 + 可外呼 + A/B 层 + 有课堂资产。
   加盟线的目标客不是连锁，是「还没连锁的好单店」。
2) 广告主_多店追加_v1.csv —— 已在网络里的主体，按多店/总部维度补一档，
   给现有广告主名单补「多店决策人」标签。
"""
import os
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
d = pd.read_csv(f"{BASE}/连锁网络_主体标注_v1.csv", dtype=str, low_memory=False).fillna("")

one = d[d["网络角色"] == "1 单体单店"].copy()
hi = one[(one["可外呼"] == "是") & one["分层"].isin(["A", "B"])
         & (one["教育宝在库"] == "是")].copy()
hi["加盟价值"] = "单体好店：有课堂资产、可直呼、无分支 → 最可能是加盟/连锁化的买方"
hi = hi.sort_values(["分层", "市", "主体名称"])
hi.to_csv(f"{BASE}/加盟_单体高潜_v1.csv", index=False, encoding="utf-8-sig")
print(f"加盟单体高潜 {len(hi):,} 家 / {hi['市'].nunique()} 城")
print(hi["细分品类"].replace("", "未标品类").value_counts().head(8).to_string())

net = d[d["网络角色"].isin(["2 直营分支(有母公司)", "3 母公司(有分支)",
                            "5 同品牌同号", "6 同号多主体", "7 跨市同号"])].copy()
net["多店角色"] = net["网络角色"].map({
    "3 母公司(有分支)": "总部(有分公司)",
    "2 直营分支(有母公司)": "分支",
    "5 同品牌同号": "同招牌多点",
    "6 同号多主体": "同号多主体",
    "7 跨市同号": "跨市同号",
})
net = net.sort_values(["多店角色", "市", "主体名称"])
net.to_csv(f"{BASE}/广告主_多店追加_v1.csv", index=False, encoding="utf-8-sig")
print(f"\n网络内主体 {len(net):,}（可外呼 {int(net['可外呼'].eq('是').sum()):,}）")
print(net["多店角色"].value_counts().to_string())
