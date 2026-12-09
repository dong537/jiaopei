# -*- coding: utf-8 -*-
"""
用页面公示电话补主号（只补「我方完全没号」的行）
================================================
v9 里有 7,498 行主号为空、但教育宝详情页公示了电话。这批号不是教育宝后台字段给的
（那条通道在 v8 已经补过），而是**平台页面上按政府公示转登的号**，属于新增信息。

只收干净号码，宁缺毋滥：
    手机 = 11 位且 1[3-9] 开头
    固话 = 0 开头的 10–12 位
    丢弃 400/800 客服号、7/8 位残号、12 位以上的脏串
补完重算「号码共用数 / 可外呼 / 分层」，因为分层依赖号码独占性。

用法： python fill_phone_from_page.py
"""
import os, re
import pandas as pd

BASE = r"C:\Users\Lenovo\WorkBuddy\2026-12-06-22-26-11\results\教培_信源扩充v2"
V9 = os.path.join(BASE, "教培_全口径主体库_v9.csv")
BAK = os.path.join(BASE, "教培_全口径主体库_v9.bak_prephone.csv")


def clean(tok):
    d = re.sub(r"\D", "", str(tok or ""))
    if len(d) == 11 and d[0] == "1" and d[1] in "3456789":
        return d, "手机"
    if d.startswith("0") and 10 <= len(d) <= 12:
        return d, "固话"
    return "", ""


def split(cell):
    mob, tel = [], []
    for t in str(cell).split(" / "):
        d, k = clean(t)
        if not d:
            continue
        (mob if k == "手机" else tel).append(d)
    pick = mob + tel                       # 手机优先
    return pick


def main():
    d = pd.read_csv(V9, dtype=str, low_memory=False).fillna("")
    print(f"读入 {len(d):,} 行 × {len(d.columns)} 列")
    d.to_csv(BAK, index=False, encoding="utf-8-sig")

    need = ((d["主号"].str.strip() == "") & (d["平台页状态"] == "在线")
            & (d["平台页公示电话"].str.strip() != ""))
    print(f"可补号 {int(need.sum()):,} 行")

    filled = 0
    for i in d.index[need]:
        nums = split(d.at[i, "平台页公示电话"])
        if not nums:
            continue
        d.at[i, "主号"] = nums[0]
        d.at[i, "备号1"] = nums[1] if len(nums) > 1 else ""
        d.at[i, "备号2"] = nums[2] if len(nums) > 2 else ""
        d.at[i, "主号类型"] = "手机" if len(nums[0]) == 11 and nums[0][0] == "1" else "固话"
        d.at[i, "电话来源"] = "教育宝页面"
        d.at[i, "电话外核"] = "页面补号(未外核)"
        d.at[i, "可外呼"] = "是"
        filled += 1
    print(f"实际补入 {filled:,} 行")

    # ---- 重算号码共用数与分层 ----
    print("== 重算共用数与分层 ==")
    keys = d["主号"].map(lambda x: re.sub(r"\D", "", str(x or "")))
    share = keys[keys != ""].value_counts()
    d["号码共用数"] = keys.map(lambda k: str(int(share.get(k, 0))) if k else "0")
    lv = d["等级"].str.strip()
    t = d["主号类型"].values
    s = d["号码共用数"].astype(int).values
    g = lv.values
    lay, why = [], []
    for i in range(len(d)):
        if not t[i] or t[i] == "空":
            lay.append("N"); why.append("无号码(需补号)")
        elif t[i] == "固话":
            lay.append("D"); why.append("固话")
        elif s[i] <= 1 and g[i] != "C":
            lay.append("A"); why.append("手机+独家号+" + (g[i] or "无等级"))
        elif s[i] <= 3:
            lay.append("B"); why.append(f"手机+共用{s[i]}号")
        else:
            lay.append("C"); why.append(f"手机+共用{s[i]}号")
    d["分层"] = lay
    d["分层理由"] = why
    print("   分层:", d["分层"].value_counts().to_dict())
    print("   可外呼:", d["可外呼"].value_counts().to_dict())

    d.to_csv(V9, index=False, encoding="utf-8-sig")
    print(f"→ v9 重写完成（{len(d):,} 行）")
    print("   有主号:", int(d["主号"].str.strip().ne("").sum()))


if __name__ == "__main__":
    main()
