# -*- coding: utf-8 -*-
"""广告主候选：从 43.8 万主体里挑出「会花钱投广告」的民办企业

三条筛选逻辑（缺一条就不是广告客户）：
  1. 能投 —— 学科类培训被《双减》明确禁止在报刊/电视/网络平台投放广告，
     所以「学科辅导」单类直接排除，托管只做社区口碑、投放意愿低。
  2. 有钱 —— 参保人数（有员工才有市场部）优先，缺失时用注册资本兜底。
  3. 有动力 —— 连锁/多校区（统一投放）、成立 1–5 年（扩张期招生压力最大）。

不把「有办学许可证」做成硬门槛：全库 92.5% 没有证照证据，
硬卡只剩 2,270 家。资质改为加分项 + 话术提示（无证=先帮办资质，本身就是卖点）。

输出：
  广告主_候选_v1.csv        工商口径全量打分（394,822，含禁投标记）
  广告主_分档_分省.csv      省 × 档
  广告主_首批5000_v1.csv    S+A 档，每城保底，按主号去重
  广告主_分档_赛道.csv      档 × 赛道
"""
import re
import pandas as pd

BASE = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/教培_信源扩充v2"
from recat_v7 import SUB_RULES

# 赛道分：政策允许 + 客单价 + 投放习惯
CAT = {
    "艺术素质": 30, "科技科创": 30, "体育培训": 28, "语言培训": 26, "职业培训": 20,
    "职业技能": 20, "综合培训": 12, "未细分": 10, "托管": 8, "学前托育": 18,
    "学科辅导": 0,
}
BAN_WORD = ("学科辅导",)

# 教育宝品类（中文，来自 jb_merge.cat_cn）→ 主赛道
# 平台收录的 1.5 万主体没有工商细分标签，用平台自己挂的品类兜底，
# 否则它们全落「未细分」拿 10 分，价值被系统性低估
JB_TRACK = {
    "跆拳道": "体育培训", "篮球": "体育培训", "游泳": "体育培训", "乒乓球": "体育培训",
    "羽毛球": "体育培训", "足球": "体育培训", "少儿体能": "体育培训", "健美操": "体育培训",
    "拳击": "体育培训", "武术": "体育培训", "散打": "体育培训", "马术": "体育培训",
    "轮滑": "体育培训", "围棋": "体育培训", "跳绳": "体育培训", "健身": "体育培训",
    "体育舞蹈": "体育培训", "瑜伽": "体育培训",
    "拉丁舞": "艺术素质", "中国舞": "艺术素质", "街舞": "艺术素质", "古典舞": "艺术素质",
    "芭蕾舞": "艺术素质", "爵士舞": "艺术素质", "民族舞": "艺术素质", "舞蹈艺考": "艺术素质",
    "声乐": "艺术素质", "古筝": "艺术素质", "钢琴": "艺术素质", "架子鼓": "艺术素质",
    "吉他": "艺术素质", "音乐": "艺术素质", "书法美术": "艺术素质", "美术培训": "艺术素质",
    "美术": "艺术素质", "艺术作品集": "艺术素质", "手工": "艺术素质",
    "职业技能": "职业培训", "会计": "职业培训", "电工": "职业培训", "叉车": "职业培训",
    "专升本": "职业培训", "成人高考": "职业培训", "保育员": "职业培训",
    "养老护理": "职业培训", "家政服务": "职业培训", "企业财务": "职业培训",
    "计算机": "职业培训", "心理咨询": "职业培训",
}


def track(name, cat):
    """主赛道按名称优先——招牌挂什么，市场部就投什么"""
    for k, kws in SUB_RULES:
        if any(w in str(name) for w in kws):
            return k
    first = str(cat).split("、")[0]
    return first if first else "未细分"


def cat_score(t):
    return CAT.get(t, 12)


def scale_score(ins, cap):
    """规模分 30：参保人数是硬指标，没有就用注册资本"""
    if pd.notna(ins):
        if ins >= 50:
            return 30, f"参保{int(ins)}人"
        if ins >= 10:
            return 24, f"参保{int(ins)}人"
        if ins >= 1:
            return 12, f"参保{int(ins)}人"
        return 4, "参保0人"
    if pd.notna(cap):
        if cap >= 1000:
            return 18, f"注册资本{cap:g}万(无参保数据)"
        if cap >= 200:
            return 14, f"注册资本{cap:g}万(无参保数据)"
        if cap >= 50:
            return 10, f"注册资本{cap:g}万(无参保数据)"
        if cap >= 10:
            return 6, f"注册资本{cap:g}万(无参保数据)"
        return 3, f"注册资本{cap:g}万(无参保数据)"
    return 2, "规模未知"


def chain_score(n):
    if n >= 5:
        return 15
    if n >= 3:
        return 12
    if n >= 2:
        return 8
    return 0


def yr_score(d, today_year=2026):
    try:
        y = int(str(d)[:4])
    except Exception:
        return 3
    if y < 1990:
        return 3
    age = today_year - y
    if age >= 3:
        return 10
    if age >= 1:
        return 7          # 新店，招生压力最大
    return 4


def advice(tier, ev, chain, ins):
    if chain >= 3:
        return "连锁/多校区：直接找总部谈年度框架，一签多店"
    if ev == "名单许可证号":
        return "有证有预算：可直接上投放方案"
    if ev == "政府名单":
        return "在公示名单内：资质可信，谈投放"
    if pd.notna(ins) and ins >= 10:
        return "有团队无证照：先帮办资质再投（资质＝第一卖点）"
    return "小微主体：本地生活/朋友圈小额投放"


def main():
    use = ["主体名称", "统一社会信用代码", "口径", "登记类型", "细分品类", "分层", "省", "市",
           "区县", "主号", "备号1", "主号类型", "证照证据", "名单条数", "等级", "经营状态",
           "成立日期", "地址", "法定代表人", "入库通道", "教育宝品类", "教育宝注册资本",
           "门店地址", "课程数", "点评数", "实测校区数"]
    d = pd.read_csv(f"{BASE}/教培_全口径主体库_v9.csv", low_memory=False, dtype=str, usecols=use).fillna("")
    print("全量", len(d))

    g = pd.read_csv(f"{BASE}/教培_商家库_v32.csv", low_memory=False, dtype=str,
                    usecols=["统一社会信用代码", "参保人数", "注册资本_万元", "主体类型"]) \
        .drop_duplicates("统一社会信用代码")
    d = d.merge(g, on="统一社会信用代码", how="left")
    d["ins"] = pd.to_numeric(d["参保人数"], errors="coerce")
    d["cap"] = pd.to_numeric(d["注册资本_万元"], errors="coerce")
    # 平台收录通道不在商家库，规模只能靠教育宝的注册资本，不要当「规模未知」
    d["cap"] = d["cap"].fillna(pd.to_numeric(d["教育宝注册资本"], errors="coerce"))

    # 只留营利口径（工商登记），民非/社团/事业单位一律不进广告池
    d = d[d["口径"] == "营利(工商)"].copy()
    print("营利口径", len(d))

    d["主赛道"] = [track(n, c) if str(c).strip() else JB_TRACK.get(str(j), "未细分")
                 for n, c, j in zip(d["主体名称"], d["细分品类"], d["教育宝品类"])]
    d["可投性"] = ["禁投(学科类广告受限)" if t in BAN_WORD else "可投" for t in d["主赛道"]]

    # 连锁：同主号挂几家——但「共享号（疑代办/园区总机）」不算连锁，
    # 否则一个 0532-1234567 能把 52 家不相干的小机构打成「连锁集团」
    ph = pd.read_csv(f"{BASE}/决策人_去重号码_v1.csv", low_memory=False, dtype=str,
                     usecols=["号码", "号码性质"]).drop_duplicates("号码").set_index("号码")["号码性质"]
    p = d["主号"].fillna("").map(lambda x: re.sub(r"[^0-9]", "", x))
    grp = p[p != ""].value_counts()
    d["连锁主体数"] = p.map(grp).fillna(1).astype(int)
    d["号码性质"] = p.map(ph).fillna("")
    fake = d["号码性质"].str.startswith("共享号") | d["号码性质"].eq("400客服线")
    d.loc[fake, "连锁主体数"] = 1

    sc = [scale_score(i, c) for i, c in zip(d["ins"], d["cap"])]
    d["规模分"] = [x[0] for x in sc]
    d["规模依据"] = [x[1] for x in sc]
    d["赛道分"] = [cat_score(t) for t in d["主赛道"]]
    d["资质分"] = d["证照证据"].map({"名单许可证号": 15, "政府名单": 8, "民政登记": 8, "无": 0}).fillna(0).astype(int)
    d["连锁分"] = [chain_score(n) for n in d["连锁主体数"]]
    d["稳定分"] = [yr_score(x) for x in d["成立日期"]]

    d["总分"] = d[["赛道分", "规模分", "资质分", "连锁分", "稳定分"]].sum(axis=1)
    d.loc[d["可投性"].str.startswith("禁投"), "总分"] = 0

    def tier(r):
        if r["可投性"].startswith("禁投"):
            return "X"
        s = r["总分"]
        if s >= 78:
            return "S"
        if s >= 65:
            return "A"
        if s >= 50:
            return "B"
        return "C"

    d["分档"] = d.apply(tier, axis=1)
    d["销售建议"] = [advice(t, e, c, i) for t, e, c, i in
                    zip(d["分档"], d["证照证据"], d["连锁主体数"], d["ins"])]
    print("\n分档", d["分档"].value_counts().to_dict())
    print("可投性", d["可投性"].value_counts().to_dict())

    cols = ["分档", "总分", "主体名称", "统一社会信用代码", "主号", "主号类型", "备号1",
            "省", "市", "区县", "地址", "主赛道", "细分品类", "主体类型", "参保人数",
            "注册资本_万元", "成立日期", "证照证据", "名单条数", "分层", "连锁主体数",
            "可投性", "规模依据", "销售建议", "赛道分", "规模分", "资质分", "连锁分", "稳定分",
            "号码性质", "入库通道", "教育宝品类", "门店地址", "课程数", "实测校区数"]
    o = d.sort_values(["分档", "总分", "连锁主体数", "名单条数"],
                      ascending=[True, False, False, False]).copy()
    o["顺序号"] = range(1, len(o) + 1)
    o[["顺序号"] + cols].to_csv(f"{BASE}/广告主_候选_v1.csv", index=False, encoding="utf-8-sig")
    print("写出 广告主_候选_v1.csv", len(o))

    # 分档 × 省
    t = o.pivot_table(index="省", columns="分档", values="主体名称", aggfunc="count").fillna(0).astype(int)
    for k in ["S", "A", "B", "C", "X"]:
        if k not in t:
            t[k] = 0
    t = t[["S", "A", "B", "C", "X"]]
    t["合计"] = t.sum(axis=1)          # 先算合计，避免把 S+A 重复计入
    t["S+A"] = t["S"] + t["A"]
    t = t.sort_values("S+A", ascending=False)
    t.to_csv(f"{BASE}/广告主_分档_分省.csv", encoding="utf-8-sig", index_label="省")
    print("\n分省 top8\n", t.head(8).to_string())

    # 档 × 赛道
    m = o[o["分档"] != "X"].pivot_table(index="主赛道", columns="分档",
                                        values="主体名称", aggfunc="count").fillna(0).astype(int)
    m["合计"] = m.sum(axis=1)
    m = m.sort_values("合计", ascending=False)
    m.to_csv(f"{BASE}/广告主_分档_赛道.csv", encoding="utf-8-sig", index_label="主赛道")
    print("\n档×赛道\n", m.to_string())

    # 首批 5,000：S+A 全上，不够用 B 档按分补；按主号去重；每城保底 2 条
    ready = o[o["分档"].isin(["S", "A", "B"]) & (o["主号"] != "")].copy()
    ready["_kr"] = ready["分档"].map({"S": 0, "A": 1, "B": 2})
    ready = ready.sort_values(["_kr", "总分", "连锁主体数"], ascending=[True, False, False])
    ready = ready.drop_duplicates("主号")
    cap_n = 5000
    first, seen_city = [], {}
    for _, r in ready.iterrows():
        c = r["市"]
        if seen_city.get(c, 0) < 2:
            first.append(r)
            seen_city[c] = seen_city.get(c, 0) + 1
        if len(first) >= cap_n * 0.5:
            break
    got = {x.name for x in first}
    for _, r in ready.iterrows():
        if len(first) >= cap_n:
            break
        if r.name not in got:
            first.append(r)
    pack = pd.DataFrame(first).head(cap_n).reset_index(drop=True)
    pack["顺序号"] = range(1, len(pack) + 1)
    pack[["顺序号"] + cols].to_csv(f"{BASE}/广告主_首批打单_v1.csv", index=False, encoding="utf-8-sig")
    print("\n首批", len(pack), "城", pack["市"].nunique(), "省", pack["省"].nunique(),
          "电话唯一", pack["主号"].nunique())
    print("首批档位", pack["分档"].value_counts().to_dict())
    print("候选池(S+A+B 去重号码)", len(ready))


if __name__ == "__main__":
    main()
