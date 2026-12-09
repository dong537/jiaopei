# -*- coding: utf-8 -*-
"""
可验证样例：给销售一个「当场能打开」的清单
==========================================
从 v9 里挑「页面在线 + 电话外核一致 + 有主号」的主体，优先 S/A 广告主与平台在营池，
按分层排序取前 200 家。每条带：页面链接、核验日期、页面电话、我们主号。
用途：客户质疑「是不是真的」时，直接甩链接。

用法： python verify_sample.py
产物： 可验证样例_200家.csv
"""
import os
import pandas as pd

BASE = r"C:\Users\Lenovo\WorkBuddy\2026-12-06-22-26-11\results\教培_信源扩充v2"
V9 = os.path.join(BASE, "教培_全口径主体库_v9.csv")


def main():
    d = pd.read_csv(V9, dtype=str, low_memory=False,
                    usecols=["主体名称", "统一社会信用代码", "省", "市", "区县", "地址",
                             "门店地址", "主号", "分层", "等级", "教育宝页面", "教育宝在库",
                             "平台页状态", "平台页类型", "平台页更新日", "平台页公示电话", "页面核验链接",
                             "外部核验日", "电话外核", "教育宝品类", "家长实付中位"]).fillna("")
    q = d[(d["平台页状态"] == "在线") & (d["电话外核"] == "一致") & (d["主号"].str.strip() != "")].copy()
    print(f"候选 {len(q):,} 家（在线 + 电话外核一致 + 有主号）")
    # 页面可能是多值，取第一个
    # 优先用归位后的链接：489 条原链接已 404，给客户必须给能打开的那条
    q["_page"] = q["页面核验链接"].where(q["页面核验链接"].str.strip() != "",
                                        q["教育宝页面"].map(lambda x: str(x).split(" / ")[0].strip()))
    q = q[q["_page"].str.startswith("http")]
    order = {"A": 0, "B": 1, "C": 2, "D": 3, "N": 4}
    q["_o"] = q["分层"].map(lambda x: order.get(str(x).strip(), 9))
    # 先按分层排，再每城最多取 3 家，最后回头按分层截前 200——避免样例全挤在少数几个城市
    q = q.sort_values(["_o", "市", "主体名称"]).drop_duplicates("统一社会信用代码")
    q = q.groupby("市", group_keys=False).head(3).sort_values(["_o", "市", "主体名称"])
    out = q.head(200)[["主体名称", "省", "市", "区县", "门店地址", "主号", "分层", "等级",
                       "教育宝品类", "家长实付中位", "页面" if False else "_page",
                       "平台页类型", "平台页公示电话", "平台页更新日", "外部核验日", "电话外核"]].copy()
    out.columns = ["主体名称", "省", "市", "区县", "门店地址", "主号", "分层", "等级",
                   "平台品类", "家长实付中位(元)", "验证链接", "页面类型", "页面公示电话",
                   "页面更新日", "核验日期", "电话比对"]
    out.to_csv(os.path.join(BASE, "可验证样例_200家.csv"), index=False, encoding="utf-8-sig")
    print(f"→ 可验证样例_200家.csv ({len(out)} 行)")
    print("   分层:", out["分层"].value_counts().to_dict())
    print("   城市:", out["市"].nunique(), "个")


if __name__ == "__main__":
    main()
