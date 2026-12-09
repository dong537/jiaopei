# -*- coding: utf-8 -*-
"""号码视角：把 43.8 万「主体」折叠成「决策人」

为什么需要这一步：
  - 外呼系统加载的是号码，不是主体。437,725 行里有 264,626 个主号，但唯一主号只有 234,465 个
    → 有 30,161 行是在同一个号码上重复拨号（连锁/同址/同法人），等于白打 11% 的首呼。
  - 反过来，一个号码背后挂 3–5 个主体的情况有 1.7 万个号（覆盖 4.8 万主体）——
    这不是脏数据，是「一个老板开了几家店」，应当一次通话谈多单，而不是分三次打。

输出：
  决策人_去重号码_v1.csv   每号一行（234,465）
  决策人_分省.csv          31 省 × 号码口径
  外呼_排期_v1.csv         按唯一号数切批，含坐席日与预计日期
"""
import re
import pandas as pd

BASE = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/教培_信源扩充v2"
SRC = f"{BASE}/教培_全口径主体库_v9.csv"   # v9：v8 加教育宝通道 + 页面核验列

from recat_v7 import SUB_RULES


def digits(p):
    return re.sub(r"\D", "", str(p or ""))


def main_cat(name, cat):
    for k, kws in SUB_RULES:
        if any(w in str(name) for w in kws):
            return k
    return str(cat).split("、")[0] if cat else "未细分"


def advice(ev):
    """按证照证据给三种开场，无证的必须写明勿承诺合规"""
    if ev == "名单许可证号":
        return "可报证号开场：贵校办学许可证 XX，我们是…"
    if ev == "政府名单":
        return "名单开场：贵校在 XX 局公示名单内，我们是…"
    return "勿承诺合规：只说「查到贵校在做 XX 培训」"


JUNK = {"1234567", "7654321", "12345678", "87654321", "0000000", "00000000",
        "13800138000", "13800138001", "13900000000", "13000000000", "15800000000"}


def kind(ph, cnt, same_legal):
    """号码性质：专属 / 连锁（同老板）/ 共用 / 共享（疑代办、园区总机）"""
    if len(ph) >= 10 and ph.startswith("400"):
        return "400客服线"
    if cnt == 1:
        return "专属号"
    if same_legal == "是":
        return "连锁号"
    if cnt >= 4:
        return "共享号(疑代办)"
    return "共用号"


def quality(ph):
    body = ph[3:] if ph.startswith("0") and len(ph) >= 10 else (ph[1:] if ph.startswith("1") and len(ph) == 12 else ph)
    if len(set(body)) <= 2 or body in JUNK or (len(ph) == 11 and ph[0] == "1" and ph[1] not in "3456789"):
        return "低质量"
    return "正常"


def pick(rows):
    """组内代表主体：证照证据优先 → 名单条数多 → 分层靠前 → 成立早"""
    rank_ev = {"名单许可证号": 0, "政府名单": 1, "无": 2}
    rank_t = {"A": 0, "B": 1, "C": 2, "D": 3, "N": 4}
    return sorted(rows, key=lambda r: (rank_ev.get(r["证照证据"], 3),
                                       -int(r["名单条数"] or 0),
                                       rank_t.get(r["分层"], 5),
                                       r["成立日期"] or "9999"))[0]


def main():
    use = ["主体名称", "统一社会信用代码", "省", "市", "区县", "地址", "主号", "备号1", "备号2",
           "主号类型", "分层", "细分品类", "证照证据", "名单条数", "等级", "法定代表人",
           "成立日期", "经营状态", "代码可疑", "可外呼", "名单属性"]
    d = pd.read_csv(SRC, low_memory=False, dtype=str, usecols=use).fillna("")
    d["_p"] = d["主号"].map(digits)
    print("读入", len(d), "有主号", (d["_p"] != "").sum())

    d = d[d["_p"] != ""].copy()
    # 主号类型重判，防止上游把 010-xxxx 记成手机
    d["_p"] = d["_p"].where(d["_p"].str.len().between(7, 12), "")
    d = d[d["_p"] != ""]

    rank_t = {"A": 0, "B": 1, "C": 2, "D": 3, "N": 4}
    out = []
    for ph, g in d.groupby("_p", sort=False):
        rows = g.to_dict("records")
        rep = pick(rows)
        names = [r["主体名称"] for r in rows]
        tiers = [r["分层"] for r in rows]
        best_t = sorted(tiers, key=lambda x: rank_t.get(x, 5))[0]
        evs = [r["证照证据"] for r in rows]
        best_ev = sorted(evs, key=lambda x: {"名单许可证号": 0, "政府名单": 1}.get(x, 2))[0]
        cities = sorted({r["市"] for r in rows if r["市"]})
        legs = {r["法定代表人"] for r in rows if r["法定代表人"]}
        n_list = max(int(r["名单条数"] or 0) for r in rows)
        cnt = len(rows)
        # 排序分：连锁优先（一话多单）、A 层、有证号、名单厚
        score = (0 if best_t == "A" else 1) * 1000 + {"名单许可证号": 0, "政府名单": 100, "民政登记": 150, "无": 200}.get(best_ev, 250) \
                + max(0, 200 - cnt * 10) + min(99, n_list * 3) + (0 if rep["代码可疑"] == "" else 50)
        out.append({
            "号码": ph,
            "主号类型": "手机" if len(ph) == 11 and ph[0] == "1" else "固话",
            "关联主体数": cnt,
            "代表主体": rep["主体名称"],
            "关联主体": " / ".join(names[:4]) + ("…" if len(names) > 4 else ""),
            "代表分层": rep["分层"],
            "最优分层": best_t,
            "证照证据": best_ev,
            "主赛道": main_cat(rep["主体名称"], rep["细分品类"]),
            "细分品类": rep["细分品类"],
            "等级": rep["等级"],
            "名单条数": n_list,
            "省": rep["省"],
            "市": rep["市"],
            "区县": rep["区县"],
            "地址": rep["地址"],
            "法定代表人": rep["法定代表人"],
            "同法人": "是" if len(legs) == 1 else ("否" if len(legs) > 1 else ""),
            "跨城": "是" if len(cities) > 1 else "否",
            "城市数": len(cities),
            "备号1": rep["备号1"],
            "备号2": rep["备号2"],
            "经营状态": rep["经营状态"],
            "代码可疑": rep["代码可疑"],
            "经营异常": "是" if any(r["经营状态"] in ("注销", "吊销", "撤销", "停业", "清算") for r in rows) else "否",
            "号码性质": "",
            "号码可信度": quality(ph),
            "拨打建议": advice(best_ev),
            "排序分": score,
        })

    o = pd.DataFrame(out)
    o["号码性质"] = [kind(a, b, c) for a, b, c in zip(o["号码"], o["关联主体数"], o["同法人"])]
    o = o.sort_values(["排序分", "关联主体数", "名单条数"], ascending=[True, False, False]).reset_index(drop=True)
    o.insert(0, "顺序号", range(1, len(o) + 1))
    print("写出决策人视图", len(o), "唯一号")
    print("  手机", (o["主号类型"] == "手机").sum(), " 固话", (o["主号类型"] == "固话").sum())
    print("  分层(最优)", o["最优分层"].value_counts().to_dict())
    print("  关联≥2 主体", (o["关联主体数"] >= 2).sum(), "覆盖主体", o.loc[o["关联主体数"] >= 2, "关联主体数"].sum())
    print("  跨城号", (o["跨城"] == "是").sum())
    print("  号码性质", o["号码性质"].value_counts().to_dict())
    print("  可信度", o["号码可信度"].value_counts().to_dict())

    # 分省
    o["_A"] = (o["最优分层"] == "A").astype(int)
    o["_B"] = (o["最优分层"] == "B").astype(int)
    o["_C"] = (o["最优分层"] == "C").astype(int)
    o["_D"] = (o["最优分层"] == "D").astype(int)
    p = o.groupby("省").agg(唯一号=("号码", "count"), A=("_A", "sum"), B=("_B", "sum"),
                            C=("_C", "sum"), D=("_D", "sum"),
                            跨城号=("跨城", lambda s: (s == "是").sum()),
                            连锁号=("关联主体数", lambda s: (s >= 2).sum()))
    p["A占比"] = (p["A"] / p["唯一号"] * 100).round(1)
    # 团队日：30 坐席 × 80 通/日 = 2,400 通/日（只算 A 层，B/C/D 是补充池）
    p["团队日"] = (p["A"] / 2400).round(1)
    p = p.sort_values("A", ascending=False)
    p.to_csv(f"{BASE}/决策人_分省.csv", encoding="utf-8-sig", index_label="省")
    print("\n分省 top6\n", p.head(6).to_string())

    # 排期：按 A 号数切批，每批 30 坐席 × 10 个工作日 = 24,000 号
    BATCH = 24000
    rows, i, cur, acc = [], 1, 0, 0
    provs = list(p.index)
    # 省不拆（销售按省分片），省太大再切
    for prov in provs:
        n = int(p.loc[prov, "A"])
        left = n
        while left > 0:
            take = min(BATCH - cur, left) if cur else min(BATCH, left)
            rows.append({"批次": i, "省": prov, "本批号码": take})
            left -= take
            cur += take
            if cur >= BATCH:
                i += 1
                cur = 0
    sch = pd.DataFrame(rows)
    sch["批内累计"] = sch.groupby("批次")["本批号码"].cumsum()
    sch["累计"] = sch["本批号码"].cumsum()
    sch["本批工作日"] = (sch["本批号码"] / 2400).round(0)
    sch["累计工作日"] = (sch["累计"] / 2400).round(0)
    sch.to_csv(f"{BASE}/外呼_排期_v1.csv", index=False, encoding="utf-8-sig")
    print("\n批次数", sch["批次"].max(), "总号", int(sch["本批号码"].sum()),
          "总工作日", round(sch["本批号码"].sum() / 2400, 1))

    # 连锁大客户：同老板 + 一个号挂 ≥3 个主体 → 一次通话谈多店，应交大客户组
    o["_n"] = pd.to_numeric(o["关联主体数"])
    big = o[(o["号码性质"] == "连锁号") & (o["_n"] >= 3)].copy()
    big.to_csv(f"{BASE}/决策人_连锁大客户.csv", index=False, encoding="utf-8-sig")
    print("连锁大客户号", len(big), "覆盖主体", int(big["_n"].sum()),
          "跨城", (big["跨城"] == "是").sum())
    print(big.head(5)[["号码", "关联主体数", "代表主体", "市", "主赛道"]].to_string(index=False))

    # 假号/代办号：共享号挂 ≥5 或可信度低质量 → 从外呼池剔除，转「园区/中介」
    bad = o[((o["号码性质"] == "共享号(疑代办)") & (o["_n"] >= 5)) | (o["号码可信度"] == "低质量")].copy()
    bad.to_csv(f"{BASE}/决策人_假号代办.csv", index=False, encoding="utf-8-sig")
    print("假号/代办号", len(bad), "覆盖主体", int(bad["_n"].sum()),
          "最大挂靠", int(bad["_n"].max()) if len(bad) else 0)
    print(bad.nlargest(5, "_n")[["号码", "_n", "代表主体", "市", "号码性质"]].to_string(index=False))
    o.drop(columns=["_n"]).to_csv(f"{BASE}/决策人_去重号码_v1.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    main()
