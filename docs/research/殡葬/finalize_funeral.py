# -*- coding: utf-8 -*-
"""
殡葬名单核验收口
1. 修正平台模板报错造成的误判（缺图≠下架）
2. 出最终交付表
3. 抽 300 条人工核对表（按机构类型分层）
"""
import json
import re

import pandas as pd

SRC = "deliverables/殡葬_名单状态核验_全量.csv"
OUT_MAIN = "deliverables/殡葬_名单_状态核验交付版.csv"
OUT_SAMPLE = "deliverables/殡葬_抽样300条_人工核对表.csv"

d = pd.read_csv(SRC, dtype=str, low_memory=False)
errl = json.load(open("_verify/err_kind.json", encoding="utf-8"))
d["_id"] = d["来源URL"].str.split("id=").str[-1]
kind = d["_id"].map(errl)

# 平台模板报错：缺图 → 记录仍在；记录缺失 → 真疑似撤并
mask_img = kind == "缺图"
d.loc[mask_img, "状态核验"] = "在册（页面异常）"
d.loc[mask_img, "电话一致"] = "页面异常无电话块"
mask_miss = kind == "其他"
d.loc[mask_miss, "状态核验"] = "记录缺失"

print("=== 状态核验（修正后）===")
print(d["状态核验"].value_counts().to_string())
print("\n=== 电话比对 ===")
print(d["电话一致"].value_counts().to_string())

# 交付可信度分级
def grade(r):
    if r["状态核验"] == "在册" and r["电话一致"] == "一致":
        return "A 已双核"
    if r["状态核验"] == "在册（页面异常）":
        return "B 在册但页面异常"
    return "C 需人工确认"

d["核验等级"] = d.apply(grade, axis=1)
print("\n=== 核验等级 ===")
print(d["核验等级"].value_counts().to_string())

d.drop(columns=["_id"]).to_csv(OUT_MAIN, index=False, encoding="utf-8-sig")

# 分层抽 300：殡仪馆全抽不满则按比例
d["_g"] = d["机构类型"].map(lambda x: "殡仪馆" if "殡仪馆" in str(x) else
                            ("骨灰堂" if "骨灰堂" in str(x) else "公墓"))
n = len(d)
alloc = {"殡仪馆": 180, "骨灰堂": 80, "公墓": 40}
parts = []
for g, k in alloc.items():
    sub = d[d["_g"] == g]
    parts.append(sub.sample(min(k, len(sub)), random_state=2026))
smp = pd.concat(parts)
# C 级全部塞进抽样表，确保人工先看问题件
c = d[d["核验等级"].str.startswith("C")]
smp = pd.concat([smp, c]).drop_duplicates("机构名称")
smp["核对结论"] = ""
smp["核对人"] = ""
smp["核对日期"] = ""
cols = ["机构名称", "机构类型", "省份", "城市", "区县", "地址", "电话",
        "状态核验", "电话一致", "核验等级", "来源名称", "来源URL", "核对结论", "核对人", "核对日期"]
smp[cols].sort_values(["核验等级", "省份"]).to_csv(OUT_SAMPLE, index=False, encoding="utf-8-sig")

print(f"\n已写 {OUT_MAIN} ({len(d)} 行)")
print(f"已写 {OUT_SAMPLE} ({len(smp)} 行，其中 A {len(smp[smp['核验等级'].str.startswith('A')])} / "
      f"B {len(smp[smp['核验等级'].str.startswith('B')])} / C {len(smp[smp['核验等级'].str.startswith('C')])})")
