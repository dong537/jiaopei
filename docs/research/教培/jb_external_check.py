# -*- coding: utf-8 -*-
"""
把教育宝页面核验结果并入主体库 → v9
=====================================
新增 7 列（只加列，不动行数）：
    平台页状态        在线 / 失效 / 异常
    平台页类型        认领店铺（有更新时间）/ 收录页（平台按工商范围自动生成）
    平台页更新日      页面自带的「最后更新时间」
    平台页公示电话    页面公示的联系电话（最多 3 个）
    平台页地址        「关于」段里「位于…」抽出的经营地址
    外部核验日        抓取日期（本批 2026-12-09）
    电话外核          一致 / 不一致 / 页面无号 / 不可比(号码本身来自教育宝) / 未核验
    平台活跃度        近90天活跃 / 90-180天 / 停更>180天 / 无更新时间 / 页面失效

口径要点（对外必须说清，否则会被当成「政府核验」）：
  1. 这是**第三方平台实存核验**，不是工商/教育部门核验。教育宝是平台方，
     页面在架只能证明「平台仍挂这家机构」，不证明主体存续。
  2. 电话比对的**分母剔除**「电话来源=教育宝」的行——否则是自己和自己比，
     属于循环论证。
  3. 只覆盖 24,055 家（教育宝在库），占全库 5.1%，不能拿它代表 46.8 万。

用法： python jb_external_check.py
产物：
   教培_全口径主体库_v9.csv
   外部核验_汇总_v1.csv
   页面失效_清单.csv
"""
import os, re
import pandas as pd

BASE = r"C:\Users\Lenovo\WorkBuddy\2026-12-06-22-26-11\results\教培_信源扩充v2"
V8 = os.path.join(BASE, "教培_全口径主体库_v8.csv")
TSV = os.path.join(BASE, "jb_页面核验_v1.tsv")
V9 = os.path.join(BASE, "教培_全口径主体库_v9.csv")
TODAY = "2026-12-09"

CITY_SUF = ("市", "地区", "盟", "自治州", "州")


def digits(s):
    return re.sub(r"\D", "", str(s or ""))


def normphones(cell):
    out, seen = [], set()
    for t in str(cell or "").split("|"):
        d = digits(t)
        if d.startswith("86") and len(d) == 13:
            d = d[2:]
        if 7 <= len(d) <= 12 and d not in seen:
            seen.add(d); out.append(d)
    return out


def main():
    print("== 1. 读页面核验 ==")
    p = pd.read_csv(TSV, sep="\t", dtype=str).fillna("")
    p = p.drop_duplicates("url", keep="last")
    print(f"   {len(p):,} 个 URL")
    print("   状态:", p["状态"].value_counts().to_dict())
    print("   类型:", p["页面类型"].value_counts().to_dict())
    p["phs"] = p["页面电话"].map(normphones)

    print("== 2. 读 v8 ==")
    v = pd.read_csv(V8, dtype=str, low_memory=False).fillna("")
    n0 = len(v)
    print(f"   {n0:,} 行 × {len(v.columns)} 列")

    # cid → 行号（教育宝cid 可能多值，用 " / " 连接）
    idx = {}
    for i, cell in enumerate(v["教育宝cid"].values):
        for c in str(cell).split(" / "):
            c = c.strip()
            if c and c not in idx:
                idx[c] = i

    # 行号 → 核验记录（同一行多个 cid 时优先取「在线」那条）
    rank = {"在线": 0, "异常": 1, "失效": 2}
    best = {}
    miss = 0
    for cid, st in zip(p["cid"].values, p["状态"].values):
        i = idx.get(str(cid).strip())
        if i is None:
            miss += 1
            continue
        if i not in best or rank.get(st, 9) < rank.get(best[i]["状态"], 9):
            best[i] = {"状态": st}
    p["rowidx"] = p["cid"].map(lambda c: idx.get(str(c).strip(), -1))
    p = p[p["rowidx"] >= 0].copy()
    # 每行留最优
    p["rk"] = p["状态"].map(lambda s: rank.get(s, 9))
    p = p.sort_values(["rowidx", "rk"]).drop_duplicates("rowidx", keep="first")
    print(f"   命中行 {len(p):,}（未命中 {miss} 个 cid）")

    print("== 3. 建列 ==")
    m = len(v)
    col = {c: [""] * m for c in ("平台页状态", "平台页类型", "平台页更新日", "平台页公示电话",
                                 "平台页地址", "外部核验日", "电话外核", "平台活跃度",
                                 "页面核验链接")}
    n_online = n_dead = n_ph = n_match = n_mis = n_cmp = n_nophone = 0
    n_addr_fill = 0
    addr_src = [""] * m

    v_main = v["主号"].map(digits).values
    v_all = [set(normphones(x)) | set(normphones(y)) | set(normphones(z))
             for x, y, z in zip(v["主号"].values, v["备号1"].values, v["备号2"].values)]
    v_src = v["电话来源"].values

    for r in p.itertuples(index=False):
        i = int(r.rowidx)
        st, pt, upd = r.状态, r.页面类型, r.最后更新
        phs = r.phs
        loc = str(r.页面地址).strip()
        col["平台页状态"][i] = st
        col["平台页类型"][i] = pt
        col["平台页更新日"][i] = upd
        col["平台页公示电话"][i] = " / ".join(phs)
        col["平台页地址"][i] = loc
        col["外部核验日"][i] = TODAY
        col["页面核验链接"][i] = str(getattr(r, "修正URL", "") or "").strip() or r.url
        if st == "在线":
            n_online += 1
        elif st == "失效":
            n_dead += 1
        if phs:
            n_ph += 1
        # 活跃度
        if st == "失效":
            col["平台活跃度"][i] = "页面失效"
        elif not upd:
            col["平台活跃度"][i] = "无更新时间"
        else:
            try:
                dd = (pd.Timestamp(TODAY) - pd.Timestamp(upd)).days
            except Exception:
                dd = 9999
            col["平台活跃度"][i] = ("近90天活跃" if dd <= 90 else
                                "90-180天" if dd <= 180 else "停更>180天")
        # 电话外核
        src = str(v_src[i])
        if st == "失效":
            col["电话外核"][i] = "页面失效"
        elif not phs:
            col["电话外核"][i] = "页面无号"
        elif src == "教育宝" or src == "教育宝页面":
            col["电话外核"][i] = "不可比(号码来自教育宝)"
        else:
            mine = v_all[i]
            if not mine:
                col["电话外核"][i] = "本地无号可补"
                n_nophone += 1
            else:
                n_cmp += 1        # 分母只算「双方都有号」的，这是可比样本
                if any(x in mine for x in phs) or (v_main[i] and v_main[i] in phs):
                    col["电话外核"][i] = "一致"
                    n_match += 1
                else:
                    col["电话外核"][i] = "不一致"
                    n_mis += 1
        # 门店地址兜底
        if loc and not str(v["门店地址"].iat[i]).strip():
            addr_src[i] = "页面补全"
            n_addr_fill += 1

    v9 = v.copy()
    for c, arr in col.items():
        v9[c] = arr
    # 地址兜底（只在原为空时写，不覆盖已有门店地址）
    fill = [addr_src[i] == "页面补全" for i in range(m)]
    if any(fill):
        v9.loc[fill, "门店地址"] = [col["平台页地址"][i] for i in range(m) if fill[i]]

    print(f"   在线 {n_online:,} / 失效 {n_dead:,}")
    print(f"   有公示电话 {n_ph:,}；可比 {n_cmp:,}（一致 {n_match:,} / 不一致 {n_mis:,}）")
    print(f"   门店地址补全 {n_addr_fill:,}")
    v9.to_csv(V9, index=False, encoding="utf-8-sig")
    print(f"   → {os.path.basename(V9)} ({len(v9):,} 行 × {len(v9.columns)} 列)")

    # ---- 汇总 ----
    q = v9[v9["外部核验日"] != ""]
    tot = len(v9)
    rows = [
        ("库内主体", f"{tot:,}"),
        ("已做页面核验", f"{len(q):,}（{len(q)/tot*100:.2f}%）"),
        ("页面在线", f"{n_online:,}（{n_online/len(q)*100:.2f}%）"),
        ("页面失效", f"{n_dead:,}（{n_dead/len(q)*100:.2f}%）"),
        ("认领店铺页", f"{int((q['平台页类型']=='认领店铺').sum()):,}"),
        ("收录页", f"{int((q['平台页类型']=='收录页').sum()):,}"),
        ("页面公示电话", f"{n_ph:,}（{n_ph/len(q)*100:.2f}%）"),
        ("电话可比样本", f"{n_cmp:,}（双方都有号）"),
        ("本地无号可用页面补", f"{n_nophone:,}"),
        ("电话一致", f"{n_match:,}（{n_match/max(n_cmp,1)*100:.2f}%）"),
        ("电话不一致", f"{n_mis:,}（{n_mis/max(n_cmp,1)*100:.2f}%）"),
        ("门店地址补全", f"{n_addr_fill:,}"),
    ]
    s = pd.DataFrame(rows, columns=["指标", "值"])
    s.to_csv(os.path.join(BASE, "外部核验_汇总_v1.csv"), index=False, encoding="utf-8-sig")
    print("\n== 汇总 ==")
    for k, val in rows:
        print(f"   {k:<12} {val}")

    # 活跃度分布
    act = q["平台活跃度"].value_counts()
    print("   活跃度:", act.to_dict())

    # 失效清单
    dead = v9[v9["平台页状态"] == "失效"][
        ["主体名称", "统一社会信用代码", "省", "市", "经营状态", "主号",
         "电话来源", "教育宝名字" if "教育宝名字" in v9.columns else "教育宝名称",
         "教育宝页面", "平台页状态"]
    ].copy() if n_dead else pd.DataFrame()
    if len(dead):
        dead.to_csv(os.path.join(BASE, "页面失效_清单.csv"), index=False, encoding="utf-8-sig")
        print(f"   → 页面失效_清单.csv ({len(dead)} 行)")


if __name__ == "__main__":
    main()
