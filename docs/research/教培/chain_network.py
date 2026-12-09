# -*- coding: utf-8 -*-
"""经营网络识别 v2：只认可验证关系，不给品牌归属下结论

两套硬信号（都可复核）：
  1）分公司命名 → 母公司（同一法人；名称前缀在库内精确命中）
  2）同一主号挂在多个独立法人上（号码是同一串，事实成立）

一套软信号（明确标注不可当证据）：
  3）品牌词跨市同名 —— 神墨 784 家/255 城 是真加盟，但启航 345/176、阳光 280/140
     都是各地独立学校恰好重名，名称频率分不开，只能算「命名热度」。

v1 的两个 bug（本轮修掉）：
  - 05321234567 这类顺序号没过滤 → 52 家机构被并成一组「同号」
  - 执照号为空（个体户无信用代码）被算成「同照多址」→ 4 家不同机构被误合并
"""
import gc, os, re
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
SRC = f"{BASE}/教培_全口径主体库_v9.csv"

USECOLS = ["主体名称", "统一社会信用代码", "口径", "省", "市", "区县", "分层", "等级",
           "主号", "备号1", "备号2", "号码共用数", "死亡标记", "入库通道", "教育宝在库",
           "门店地址", "首校区名", "细分品类", "可外呼", "成立日期", "平台页状态",
           "家长实付中位", "课程数", "电话来源", "法定代表人"]

GENERIC = [
    "教育培训学校", "职业培训学校", "职业技能培训", "职业技术学校", "职业技术",
    "教育科技", "教育咨询", "教育信息服务", "文化艺术", "文化传播", "文化交流",
    "体育文化", "体育发展", "文化体育", "艺术培训", "体育培训", "教育培训",
    "课外辅导", "中小学生", "校外培训", "课后服务", "有限", "责任", "公司",
    "培训学校", "培训中心", "服务中心", "服务部", "经营部", "工作室",
    "连锁", "集团", "股份", "控股", "管理", "投资", "发展", "咨询", "服务",
    "科技", "技术", "信息", "网络", "智能", "数字", "文化", "艺术", "体育",
    "教育", "培训", "中心", "学校", "学院", "幼儿园", "专修", "助学", "辅导",
    "俱乐部", "会馆", "馆", "院", "社", "店", "部", "分校", "校区", "分店",
    "分公司", "分部", "广告", "传媒", "传播", "用品", "器材", "设备", "商贸",
    "商务", "实业", "企业", "经营", "管理咨询", "策划",
]
GENERIC.sort(key=len, reverse=True)
ADMIN_TAIL = ("省", "市", "区", "县", "旗", "镇", "乡", "街道", "地区", "盟", "自治州",
              "自治县", "自治区", "特别行政区", "新区")
BRANCH_RE = re.compile(r"(第?[一二三四五六七八九十\d]{0,3})?(分公司|分店|分校|教学点)$")


def load_admin_terms():
    d = pd.read_csv(SRC, dtype=str, low_memory=False, usecols=["省", "市", "区县"]).fillna("")
    terms = set()
    for col in ("省", "市", "区县"):
        for v in d[col].unique():
            v = str(v).strip()
            if len(v) < 2:
                continue
            terms.add(v)
            for t in ADMIN_TAIL:
                if v.endswith(t) and len(v) - len(t) >= 2:
                    terms.add(v[: -len(t)])
    return {t for t in terms if len(t) >= 2}


def brand_token(name, admin):
    s = re.sub(r"（[^）]*）|\([^)]*\)|【[^】]*】", "", str(name))
    s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)
    for _ in range(3):
        hit = False
        for t in sorted(admin, key=len, reverse=True):
            if s.startswith(t) and len(s) - len(t) >= 2:
                s = s[len(t):]
                hit = True
                break
        if not hit:
            break
    for _ in range(4):
        before = s
        for g in GENERIC:
            s = s.replace(g, "")
        if s == before:
            break
    s = re.sub(r"[A-Za-z0-9]", "", s)
    return s if len(s) >= 2 else ""


def core_name(n, admin):
    """去括号、去非汉字、剥行政区前缀 —— 用于比较两组主体是不是同一个招牌"""
    s = re.sub(r"[（(][^）)]*[）)]", "", str(n))
    s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)
    for _ in range(3):
        hit = False
        for t in admin:
            if s.startswith(t) and len(s) - len(t) >= 2:
                s = s[len(t):]
                hit = True
                break
        if not hit:
            break
    return s


def lcp(a, b):
    k = 0
    for x, y in zip(a, b):
        if x == y:
            k += 1
        else:
            break
    return k


def norm_phone(x):
    p = re.sub(r"\D", "", str(x))
    return p if len(p) >= 7 else ""


SEQ = ("1234567", "2345678", "3456789", "0123456", "12345678", "8765432", "9876543")


def is_junk(p):
    if p in ("13800138000", "12345678901", "11111111111", "13000000000"):
        return True
    if p.startswith(("400", "800")):
        return True
    if len(set(p)) <= 2:
        return True
    if re.search(r"(\d)\1{5,}", p):
        return True
    if any(s in p for s in SEQ):          # 顺序号：05321234567
        return True
    return False


def main():
    d = pd.read_csv(SRC, dtype=str, low_memory=False, usecols=USECOLS).fillna("")
    admin = load_admin_terms()
    d["号"] = d["主号"].map(norm_phone)
    d["品牌词"] = d["主体名称"].map(lambda x: brand_token(x, admin))
    d["执照"] = d["统一社会信用代码"].str.strip()

    alive = d[d["死亡标记"] != "是"].copy().reset_index(drop=True)
    print(f"入库 {len(d):,} → 剔死户 {len(d)-len(alive):,} → 在用 {len(alive):,}")
    del d
    alive.drop(columns=[c for c in ("备号1", "备号2", "课程数", "电话来源", "法定代表人",
                                    "成立日期", "首校区名") if c in alive.columns],
               inplace=True)
    gc.collect()
    bad = alive["号"].map(lambda p: bool(p) and is_junk(p))
    print(f"有主号 {int(alive['号'].ne('').sum()):,}；占位号剔除 {int(bad.sum()):,} "
          f"→ 可用号行 {int((alive['号'].ne('') & ~bad).sum()):,}")
    print(f"执照号缺失 {int(alive['执照'].eq('').sum()):,}（个体户/民非登记不全）")

    # ================= 一、直营网络：分公司 → 母公司 =================
    names = set(alive["主体名称"].str.strip())
    br = alive[alive["主体名称"].str.contains("分公司|分店|分校|教学点", na=False)].copy()
    rel = []
    for n, lic in zip(br["主体名称"], br["执照"]):
        s = re.sub(r"[（(][^）)]*[）)]", "", n).strip()
        kind = "分公司(同一法人)" if s.endswith("分公司") else "分店/分校(命名关联)"
        s2 = BRANCH_RE.sub("", s).strip()
        p = ""
        for k in range(len(s2), 5, -1):
            if s2[:k] in names:
                p = s2[:k]
                break
        if p and p != n and p.strip():
            rel.append((n, p, kind, lic))
    R = pd.DataFrame(rel, columns=["分支名", "母公司", "关系类型", "分支执照"])
    print(f"\n=== 直营网络 ===")
    print(f"名称含分支词 {len(br):,}，前缀命中母公司 {len(R):,} "
          f"({len(R)/max(len(br),1)*100:.1f}%)")
    agg = R.groupby("母公司").agg(分支数=("分支名", "size"),
                                分公司数=("关系类型", lambda x: (x == "分公司(同一法人)").sum()),
                                分公司_分店=("关系类型", lambda x: (x != "分公司(同一法人)").sum()))
    agg["分支数"] = agg["分支数"].astype(int)
    top = agg.sort_values("分支数", ascending=False)
    print(f"母公司 {len(agg):,} 家；分支 ≥2 的 {int((top['分支数']>=2).sum()):,} 家；"
          f"分支合计 {int(top['分支数'].sum()):,}")
    print(top.head(12).to_string())

    # 母公司 + 分支合并成一张网络表（字典查找，避免 set_index 撑内存）
    city_of = dict(zip(alive["主体名称"], alive["市"]))
    lic_of = dict(zip(alive["主体名称"], alive["执照"]))
    cat_of = dict(zip(alive["主体名称"], alive["细分品类"]))
    lay_of = dict(zip(alive["主体名称"], alive["分层"]))
    ok_of = dict(zip(alive["主体名称"], alive["可外呼"]))
    ph_of = dict(zip(alive["主体名称"], alive["号"]))
    jb_of = dict(zip(alive["主体名称"], alive["教育宝在库"]))
    grp = {pn: (list(g["分支名"]), int(g["分公司数"].iloc[0] if "分公司数" in g else 0))
           for pn, g in R.groupby("母公司")}
    rows = []
    for pn, r in top.iterrows():
        bl, n_branch_co = grp[pn]
        city = sorted({str(city_of.get(n, "")) for n in bl} - {""})
        rows.append({
            "母公司": pn,
            "母公司执照": lic_of.get(pn, ""),
            "母公司市": city_of.get(pn, ""),
            "母公司品类": cat_of.get(pn, ""),
            "分支数": int(r["分支数"]),
            "真分公司数": int(r["分公司数"]),
            "命名关联数": int(r["分公司_分店"]),
            "覆盖市数": len(city),
            "覆盖市": " | ".join(city[:8]),
            "分支名单": " | ".join(bl[:6]),
            "母公司分层": lay_of.get(pn, ""),
            "母公司可外呼": ok_of.get(pn, ""),
            "母公司主号": ph_of.get(pn, ""),
            "母公司教育宝": jb_of.get(pn, ""),
            "网络类型": "直营(分公司)" if int(r["分公司数"]) >= max(int(r["分公司_分店"]), 1) else "命名关联(待核)",
        })
    NW = pd.DataFrame(rows)
    NW["_t"] = NW["网络类型"].str.startswith("直营").map({True: 0, False: 1})
    NW = NW.sort_values(["_t", "分支数", "覆盖市数"], ascending=[True, False, False])
    NW = NW.drop(columns="_t")
    NW.to_csv(f"{BASE}/直营网络_母子公司_v1.csv", index=False, encoding="utf-8-sig")
    print(f"\n直营网络写入：{len(NW):,} 个母公司，其中直营 {int((NW['网络类型'].str.startswith('直营')).sum()):,}")
    lead = NW[(NW["分支数"].astype(int) >= 3) | (NW["覆盖市数"].astype(int) >= 2)].copy()
    lead["招商价值"] = lead.apply(
        lambda r: "区域代理候选(跨市)" if int(r["覆盖市数"]) >= 2
        else "本地多店总部(可谈打包)", axis=1)
    lead.to_csv(f"{BASE}/直营网络_招商线索_v1.csv", index=False, encoding="utf-8-sig")
    print(f"其中分支≥3 或 跨≥2 市 的招商线索 {len(lead):,} 家"
          f"（可外呼 {int(lead['母公司可外呼'].eq('是').sum()):,}）")

    # ================= 二、号码网络 =================
    ph = alive[(alive["号"] != "") & (~bad)]
    rows = []
    for p, sub in ph.groupby("号"):
        if len(sub) < 2:
            continue
        lic = {x for x in sub["执照"] if x}
        toks = {x for x in sub["品牌词"] if x}
        cats = {x for x in sub["细分品类"] if x}
        city = {x for x in sub["市"] if x}
        is_mobile = p.startswith("1") and len(p) == 11
        if len(sub) >= 8:
            q = "存疑(超大组)"
        elif (not is_mobile) and len(sub) >= 5:
            q = "存疑(固话大组)"
        else:
            q = "可信"
        cn = sorted(core_name(x, admin) for x in sub["主体名称"])
        pre = lcp(cn[0], cn[-1])
        has_br = int(sub["主体名称"].str.contains(BRANCH_RE, na=False).any())
        if has_br:
            ev = "强(分支名称关系)"
        elif pre >= 3:
            ev = "中(同招牌前缀)"
        else:
            ev = "弱(仅同号)"
        rows.append({
            "号": p, "号型": "手机" if is_mobile else "固话", "主体数": len(sub),
            "执照数": len(lic), "执照缺失数": int(len(sub) - len(lic)),
            "品牌词数": len(toks), "品类数": len(cats), "市数": len(city),
            "省数": sub["省"].nunique(), "同市": int(len(city) == 1),
            "同品牌": int(len(toks) == 1), "组质量": q,
            "名称前缀": pre, "含分支": has_br, "证据等级": ev,
            "主体名": " | ".join(sub["主体名称"].head(8)),
            "品牌词": " | ".join(sorted(toks)[:5]),
            "细分品类": " | ".join(sorted(cats)[:6]),
            "市": " | ".join(sorted(city)),
            "最好分层": sub["分层"].min(),
            "可外呼数": int(sub["可外呼"].eq("是").sum()),
            "有课堂资产": int(sub["教育宝在库"].eq("是").sum()),
            "门店地址数": int(sub["门店地址"].str.strip().ne("").sum()),
            "有实付价": int(sub["家长实付中位"].str.strip().ne("").sum()),
        })
    del ph
    gc.collect()
    net = pd.DataFrame(rows)


    def kind(r):
        if r["执照数"] == 1 and r["执照缺失数"] == 0:
            return "A 同照多址"
        if r["执照数"] == 0:
            return "E 执照号全缺"
        if r["同品牌"] and r["品牌词数"] == 1:
            return "B 同名同号"
        if r["市数"] >= 2:
            return "D 跨市同号"
        return "C 异名同号同城"


    net["类型"] = net.apply(kind, axis=1)
    net = net.sort_values(["类型", "证据等级", "主体数"], ascending=[True, True, False])
    net.to_csv(f"{BASE}/连锁网络_号码分组_v1.csv", index=False, encoding="utf-8-sig")
    print("\n=== 号码网络 ===")
    print(net.groupby("类型").agg(组数=("号", "size"), 主体=("主体数", "sum"),
                              可信组=("组质量", lambda x: (x == "可信").sum())).to_string())
    print(f"合计 {len(net):,} 组 / {int(net['主体数'].sum()):,} 主体；"
          f"组质量可信 {int((net['组质量']=='可信').sum()):,} 组")
    print("\n证据等级分布：")
    print(net.groupby("证据等级").agg(组数=("号", "size"), 主体=("主体数", "sum")).to_string())

    # ================= 三、多店老板名单（只要强/中证据） =================
    boss = net[net["类型"].isin(["B 同名同号", "C 异名同号同城", "D 跨市同号"])
               & net["证据等级"].isin(["强(分支名称关系)", "中(同招牌前缀)"]).values
               & (net["组质量"] == "可信").values].copy()
    boss["建议动作"] = boss["类型"].map({
        "B 同名同号": "同品牌同号：同一运营方多点，谈总部打包",
        "C 异名同号同城": "同招牌同号：同城多点，谈多店合作",
        "D 跨市同号": "跨市同号：区域连锁总部，谈区域代理",
    })
    boss.sort_values(["类型", "主体数"], ascending=[True, False]).to_csv(
        f"{BASE}/多店老板_名单_v1.csv", index=False, encoding="utf-8-sig")
    print(f"\n=== 多店老板（强/中证据 + 组质量可信）{len(boss):,} 组 / "
          f"{int(boss['主体数'].sum()):,} 主体 ===")
    print(boss.groupby("类型").agg(组数=("号", "size"), 主体=("主体数", "sum")).to_string())
    weak = net[(net["证据等级"] == "弱(仅同号)")]
    print(f"另有「仅同号」{len(weak):,} 组 / {int(weak['主体数'].sum()):,} 主体："
          f"名称无公共招牌，可能是园区总机/代办/同老板多品牌，不作多店证据")

    # ================= 四、命名热度（非证据） =================
    g = alive[alive["品牌词"] != ""].groupby("品牌词").agg(
        主体数=("主体名称", "size"), 市数=("市", "nunique"), 省数=("省", "nunique"),
        号数=("号", lambda x: len({v for v in x if v})),
        执照数=("执照", lambda x: len({v for v in x if v})),
        样例=("主体名称", lambda x: " | ".join(x.head(3))),
    ).reset_index()
    g["每市主体数"] = (g["主体数"] / g["市数"]).round(2)
    g["说明"] = "命名热度，不是连锁证据"
    hot = g[(g["市数"] >= 10) & (g["主体数"] >= 20)].sort_values("主体数", ascending=False)
    hot.to_csv(f"{BASE}/品牌命名热度_非证据_v1.csv", index=False, encoding="utf-8-sig")
    print(f"\n=== 命名热度（≥10 市且≥20 主体）{len(hot):,} 个词（不可当连锁证据） ===")

    # ================= 五、主体级标注（向量化，避免 apply 撑内存） =================
    parent_of = dict(zip(R["分支名"], R["母公司"]))
    has_branch = set(R["母公司"])
    ph2kind = dict(zip(net["号"], net["类型"]))
    ph2q = dict(zip(net["号"], net["组质量"]))
    NAME2ROLE = {"A 同照多址": "4 一照多址", "E 执照号全缺": "9 共用号待判",
                 "B 同名同号": "5 同品牌同号", "C 异名同号同城": "6 同号多主体",
                 "D 跨市同号": "7 跨市同号"}

    role = pd.Series("", index=alive.index)
    kser = alive["号"].map(ph2kind)
    qser = alive["号"].map(ph2q).fillna("")
    mapped = kser.map(lambda k: NAME2ROLE.get(k, "") if isinstance(k, str) else "")
    role = role.mask(mapped.ne(""), mapped)
    role = role.mask(alive["号"].eq(""), "F 无号")
    role = role.mask(role.eq("") & alive["号"].ne(""), "1 单体单店")
    role = role.mask(qser.str.startswith("存疑"), "9 共用号待判")
    role = role.mask(alive["主体名称"].isin(has_branch), "3 母公司(有分支)")
    role = role.mask(alive["主体名称"].isin(parent_of.keys()), "2 直营分支(有母公司)")
    alive["网络角色"] = role
    alive["网络证据"] = alive["号"].map(dict(zip(net["号"], net["证据等级"]))).fillna("")
    alive["所属母公司"] = alive["主体名称"].map(parent_of).fillna("")
    cols = ["主体名称", "统一社会信用代码", "口径", "省", "市", "区县", "分层", "等级",
            "主号", "号", "号码共用数", "品牌词", "网络角色", "网络证据", "所属母公司",
            "细分品类", "教育宝在库", "入库通道", "平台页状态", "门店地址", "可外呼"]
    out = alive[cols + ["死亡标记"]].sort_values(["网络角色", "市", "主体名称"])
    out.to_csv(f"{BASE}/连锁网络_主体标注_v1.csv", index=False, encoding="utf-8-sig")
    print("\n=== 主体级切分 ===")
    s = out["网络角色"].value_counts().sort_index()
    for k, v in s.items():
        print(f"  {k:24s} {v:>8,}  {v/len(out)*100:5.1f}%")

    # ================= 六、汇总 =================
    summ = [
        ("在用主体", f"{len(out):,}"),
        ("直营网络母公司", f"{len(NW):,}"),
        ("其中真分公司制", f"{int(NW['网络类型'].str.startswith('直营').sum()):,}"),
        ("分支总数(命中)", f"{len(R):,}"),
        ("分支≥2 母公司", f"{int((NW['分支数'].astype(int)>=2).sum()):,}"),
        ("号码网络组数", f"{len(net):,}"),
        ("网络覆盖主体", f"{int(net['主体数'].sum()):,}"),
        ("证据强(分支关系)", f"{int((net['证据等级']=='强(分支名称关系)').sum()):,} 组"),
        ("证据中(同招牌)", f"{int((net['证据等级']=='中(同招牌前缀)').sum()):,} 组"),
        ("证据弱(仅同号)", f"{int((net['证据等级']=='弱(仅同号)').sum()):,} 组"),
        ("多店老板组", f"{len(boss):,}"),
        ("多店老板覆盖主体", f"{int(boss['主体数'].sum()):,}"),
        ("A 同照多址", f"{int((net['类型']=='A 同照多址').sum()):,} 组"),
        ("B 同名同号", f"{int((net['类型']=='B 同名同号').sum()):,} 组"),
        ("C 异名同号同城", f"{int((net['类型']=='C 异名同号同城').sum()):,} 组"),
        ("D 跨市同号", f"{int((net['类型']=='D 跨市同号').sum()):,} 组"),
        ("E 执照号全缺", f"{int((net['类型']=='E 执照号全缺').sum()):,} 组"),
        ("命名热度词", f"{len(hot):,}"),
        ("单体单店", f"{int((out['网络角色']=='1 单体单店').sum()):,}"),
        ("无号", f"{int((out['网络角色']=='F 无号').sum()):,}"),
    ]
    pd.DataFrame(summ, columns=["项", "值"]).to_csv(
        f"{BASE}/连锁网络_汇总_v1.csv", index=False, encoding="utf-8-sig")
    print("\n=== 汇总 ===")
    for k, v in summ:
        print(f"  {k:20s} {v}")


if __name__ == "__main__":
    main()
