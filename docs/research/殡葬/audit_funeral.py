# -*- coding: utf-8 -*-
"""殡葬数据准确性审计（与教培 v10 同一套判定标准）

只认三类有客观依据的错：
  A 硬规则违背：GB32100 校验位、工信部号段、民政部行政区划、经纬度范围
  B 内部矛盾  ：派生列与输入源不一致、同行自证矛盾
  C 空白可补  ：缺失但同表可推出（区县可由地址解析）

不算错：跨省同名（城关镇公墓/西山公墓，不同地区的真实机构）、
       兵团市（民政部区划表不含兵团建制）、事业单位无工商主体。

用法：python audit_funeral.py [主表路径]
输出：准确性审计_殡葬.csv / .json + 准确性明细_殡葬_*.csv
"""
import os
import re
import sys
import json
import pandas as pd

BASE = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/殡葬_准确性v1"
SRC = sys.argv[1] if len(sys.argv) > 1 else \
    r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/工商库_殡葬交叉/deliverables/工商信息完善/殡葬_工商信息完善版_全量.csv"
DIV = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/工商库_政府目录/data/行政区划_省市区县_民政部快照.csv"
DELIV = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/工商库_殡葬交叉/deliverables/殡葬_名单_状态核验交付版.csv"

os.makedirs(BASE, exist_ok=True)
pd.set_option("display.width", 240)

# ---------------- 参考表 ----------------
dv = pd.read_csv(DIV, dtype=str).dropna(subset=["层级", "名称"])
PROV_SET = set(dv.loc[dv["层级"] == "省", "名称"].str.strip())


SUF = ("生产建设兵团", "特别行政区", "自治区", "维吾尔", "壮族", "回族", "省", "市")


def pstem(s):
    """省份归一：广西壮族自治区 → 广西；兵团并入新疆口径用于跨表比对"""
    s = str(s).strip()
    if "兵团" in s:
        return "新疆"
    changed = True
    while changed:
        changed = False
        for suf in SUF:
            if s.endswith(suf) and len(s) > len(suf):
                s = s[: -len(suf)]
                changed = True
    return s


PROV_STEM = {pstem(p) for p in PROV_SET}
MUNI = {"北京", "上海", "天津", "重庆"}

# 市 / 县 归属（省 stem + 市名 → 区县列表）
CITY_PROV, CTY_BY = {}, {}
for lvl, p, c, n in zip(dv["层级"], dv["省"].fillna(""), dv["市"].fillna(""), dv["名称"]):
    if lvl == "市":
        CITY_PROV.setdefault(str(n).strip(), set()).add(pstem(p))
    if lvl == "县":
        CTY_BY.setdefault((pstem(p), str(c).strip()), []).append(str(n).strip())
CITY_BY_PROV = {}
for c, ps in CITY_PROV.items():
    for p in ps:
        CITY_BY_PROV.setdefault(p, set()).add(c)
# 省直辖县级市也允许出现在城市字段
for (p, c), ns in CTY_BY.items():
    CITY_BY_PROV.setdefault(p, set()).update(ns)

# ---------------- 数据 ----------------
df = pd.read_csv(SRC, dtype=str, low_memory=False).fillna("")
print(f"主表 {os.path.basename(SRC)}：{len(df)} 行 / {df.shape[1]} 列")

rows = []


def add(name, mask, sev, auto, why, detail, fname):
    n = int(mask.sum())
    rows.append({"指标": name, "数量": n, "占比": round(n / len(df) * 100, 3),
                 "严重度": sev, "机器可修": auto, "判据说明": why})
    if n:
        detail.loc[mask].head(8000).to_csv(f"{BASE}/准确性明细_殡葬_{fname}.csv",
                                           index=False, encoding="utf-8-sig")
    print(f"[{sev}] {name}: {n}")


prov = df["省份"].map(pstem)
city = df["城市"].str.strip()
area = df["区县"].str.strip()
addr = df["地址"].fillna("")

# ============ A 硬规则 ============
# 1 同一省份多种写法（山东/山东省、广西/广西壮族）——不统一会让省级统计口径分裂
_sub = df.loc[prov.ne("") & ~df["省份"].str.contains("兵团", na=False), ["省份"]].copy()
_sub["stem"] = _sub["省份"].map(pstem)
_main = _sub.groupby("stem")["省份"].agg(lambda x: x.value_counts().idxmax())
_minor = _sub["省份"].ne(_sub["stem"].map(_main))
m = pd.Series(False, index=df.index)
m.loc[_minor[_minor].index] = True
add("省份写法与主流写法不一致（山东/山东省混用）", m, "中", "是",
    "同一 stem 内取众数为主流，其余标出", df, "省份写法不一")

# 2 城市不在本省区划表
MUNI_SUB = {}
for (pp, cc), ns in CTY_BY.items():
    if pp in MUNI:
        MUNI_SUB.setdefault(pp, set()).update(ns)

FUNC_ZONE = re.compile(r"(新区|开发区|示范区|工业园|高新区|管委会|管理区|省直辖县级行政区划)")


def city_bad(r):
    p, c = pstem(r["省份"]), r["城市"].strip()
    if not c or p == "" or "兵团" in r["省份"] or re.match(r"第[一二三四五六七八九十]+师", c):
        return False
    if FUNC_ZONE.search(c):
        return False
    if {c, c + "市", c + "地区", c + "盟", c + "自治州"} & CITY_BY_PROV.get(p, set()):
        return False
    if p in MUNI and c in MUNI_SUB.get(p, set()):
        return False
    return True


m = df.apply(city_bad, axis=1)
add("城市不在本省区划表（补后缀仍不匹配）", m, "高", "是", "民政部省→市名单比对，已容忍缺「市」后缀", df, "城市非法")
m_zone = df["城市"].str.strip().str.contains(FUNC_ZONE) & df["城市"].str.strip().ne("")
add("城市字段填的是功能区/层级占位（两江新区等）", m_zone, "中", "是",
    "不是地级市，下游按市聚合会漏", df, "城市功能区")

# 3 区县不在本市区划表
def area_bad(r):
    p, c, a = pstem(r["省份"]), r["城市"].strip(), r["区县"].strip()
    if not a:
        return False
    pool = CTY_BY.get((p, c), [])
    return bool(pool) and a not in pool


m = df.apply(area_bad, axis=1)
add("区县不在本市区划表", m, "高", "是", "民政部市→县名单比对", df, "区县非法")

# 4 信用代码 GB32100 校验
CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
W = [1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28]


def uscc_ok(x):
    x = str(x).strip().upper()
    if len(x) != 18:
        return None                      # 无码/长度不对，另计
    if any(ch not in CHARS for ch in x):
        return False
    s = sum(CHARS.index(ch) * w for ch, w in zip(x[:17], W))
    c = 31 - s % 31
    return (31 if c == 31 else c) % 31 == CHARS.index(x[17])


code = df["工商_统一社会信用代码"].str.strip()
chk = code.map(uscc_ok)
has = code.str.len().eq(18)
add("信用代码校验位不过", chk.eq(False), "高", "否", "GB32100 mod31", df, "信用代码校验")
add("信用代码声明有效但校验不过",
    df["工商_代码有效"].isin(["是", "True", "true"]) & chk.eq(False), "高", "是",
    "「代码有效」列与实际校验不符", df, "代码有效冲突")

# 5 号码合规
num = df["电话"].str.replace(r"[^\d,，、;； ]", "", regex=True)
main_num = num.str.split(r"[,，、;； ]").str[0].str.strip()
is_mob = main_num.str.fullmatch(r"1[3-9]\d{9}")
is_land = main_num.str.fullmatch(r"0\d{9,11}")
odd = main_num.ne("") & ~is_mob & ~is_land
add("电话位数/格式异常（短号、400、串行）", odd, "中", "否",
    "非 11 位手机、非 0 开头 10–12 位固话", df, "号码格式")

JUNK = {"13800138000", "13900000000", "13000000000", "12345678901", "11111111111"}
fake = main_num.isin(JUNK) | main_num.str.fullmatch(r"(\d)\1{6,}") | \
    main_num.str.contains(r"(1234567|7654321)$", regex=True)
fake &= main_num.ne("")
add("假号/占位号", fake, "高", "是", "固定清单 + 全同数字 + 顺序尾号", df, "假号")

# 6 经纬度
ll = df["经纬度"].fillna("")
lat = pd.to_numeric(ll.str.split(",").str[1], errors="coerce")
lng = pd.to_numeric(ll.str.split(",").str[0], errors="coerce")
m = ll.ne("") & (lat.notna()) & ((lat < 3.8) | (lat > 53.6) | (lng < 73.4) | (lng > 135.1))
add("经纬度越出中国范围", m, "中", "否", "纬度 3.8–53.6、经度 73.4–135.1", df, "经纬度")

# ============ B 内部矛盾 ============
# 7 省份 vs 工商所属省份
gp = df["工商_所属省份"].str.strip().map(pstem)
m = df["工商信息"].eq("已回填") & prov.ne("") & gp.ne("") & (prov != gp)
add("省份与工商登记省不一致", m, "高", "是", "同一主体两个省", df, "省份与工商冲突")

# 8 城市 vs 工商所属城市
gc = df["工商_所属城市"].str.strip().str.replace(r"(市|地区|盟|自治州)$", "", regex=True)
cc = city.str.replace(r"(市|地区|盟|自治州)$", "", regex=True)
m = (df["工商信息"].eq("已回填") & cc.ne("") & gc.ne("") & (cc != gc)
     & ~prov.ne(gp) & ~prov.isin(MUNI))
add("城市与工商登记市不一致（同省内）", m, "中", "是", "同省不同市", df, "城市与工商冲突")

# 8.5 工商回填误配：机构名称/地址里的市、区县 与 回填主体不一致
# 只用「地级市」层，且取地址中最先出现的那个（避免把县级市涿州市当成保定）
CITY_NAMES = sorted({c for c in CITY_PROV if str(c).endswith("市") and len(c) >= 3},
                    key=len, reverse=True)
AREAS_ALL = sorted({n for ns in CTY_BY.values() for n in ns}, key=len, reverse=True)


def first_city(t):
    pos, best = None, ""
    for c in CITY_NAMES:
        i = t.find(c)
        if i >= 0 and (pos is None or i < pos):
            pos, best = i, c
    return best


def first_area(t):
    for a in AREAS_ALL:
        if a in t:
            return a
    return ""


filled = df["工商信息"].eq("已回填")
nm_city = df["机构名称"].map(first_city)
ad_city = df["地址"].map(first_city)
g_city = df["工商_所属城市"].str.strip()
g_area = df["工商_所属区县"].str.strip()
ad_area = df["地址"].map(first_area)

_nk = lambda s: re.sub(r"[（(][^）)]*[）)]", "", str(s)).replace(" ", "").strip()
same_name = df["机构名称"].map(_nk).eq(df["工商_企业名称"].map(_nk)) & df["工商_企业名称"].astype(str).str.strip().ne("")

m_hard = filled & ~same_name & (((nm_city.ne("") & g_city.ne("") & (nm_city != g_city)) |
                                (ad_city.ne("") & g_city.ne("") & (ad_city != g_city))))
add("工商回填与机构所在地矛盾（跨市误配，强证据）", m_hard, "高", "是",
    "机构名或地址点名的市 ≠ 回填主体的市（工商主体名与机构名相同者除外）", df, "工商误配_强")

m_samename = filled & same_name & (((nm_city.ne("") & g_city.ne("") & (nm_city != g_city)) |
                                    (ad_city.ne("") & g_city.ne("") & (ad_city != g_city))))
add("同名主体的工商登记市与本地市不符（字段问题，非误配）", m_samename, "中", "否",
    "法人名一字不差 → 同一主体；是工商侧或本地城市字段写错，一处必错", df, "同名市不符")

m_mid = (filled & ~m_hard & (ad_area.ne("") & g_area.ne("") & (ad_area != g_area)))
add("工商回填区县与地址区县不符（同市内，中证据）", m_mid, "中", "否",
    "可能是注册地≠执业地，须人工判别", df, "工商误配_中")

# 9 经营状态归并
def norm_state(s):
    s = str(s).strip()
    if s in ("存续", "在业", "开业", "正常"):
        return "存续"
    if "注销" in s:
        return "注销"
    if "吊销" in s:
        return "吊销"
    if "迁" in s:
        return "迁出"
    return s


gs = df["工商_经营状态"].map(norm_state)
gn = df["工商_经营状态_归并"].map(norm_state)
m = df["工商信息"].eq("已回填") & gs.ne("") & gn.ne("") & gs.ne(gn)
add("经营状态与归并值矛盾", m, "中", "是", "同行两列自相矛盾", df, "状态矛盾")

# 10 完整度标注 vs 实际
m = df["工商信息完整度"].eq("完整(18位信用代码)") & ~has
add("标注完整但无 18 位代码", m, "高", "是", "完整度列与代码列矛盾", df, "完整度冲突")

# 11 交付版：核验等级 vs 状态核验
if os.path.exists(DELIV):
    dd = pd.read_csv(DELIV, dtype=str, low_memory=False).fillna("")
    pairs = {"A 已双核": "在册", "D 仅来源公示": "未核验（来源为地方民政局公示）",
             "B 在册但页面异常": "在册（页面异常）", "C 需人工确认": "记录缺失"}
    bad = sum(int(((dd["核验等级"] == k) & (dd["状态核验"] != v)).sum()) for k, v in pairs.items())
    rows.append({"指标": "交付版：核验等级与状态核验不对应", "数量": bad, "占比": 0.0,
                 "严重度": "中", "机器可修": "是", "判据说明": "四档映射固定，应一一对应"})
    print(f"[中] 交付版核验等级/状态不对应: {bad}")
    # 交付版电话一致 vs 实际
    dig = lambda x: re.sub(r"\D", "", str(x))
    page = dd["页面电话"].map(dig)
    own = dd["电话_主号"].map(dig)
    both = page.ne("") & own.ne("")
    agree = pd.Series([(p in o) or (o in p) for p, o in zip(page, own)], index=dd.index)
    m2 = both & ~agree & dd["电话一致"].eq("一致")
    rows.append({"指标": "交付版：称「一致」但号码并不一致", "数量": int(m2.sum()), "占比": 0.0,
                 "严重度": "高", "机器可修": "是", "判据说明": "两边抽数字后互不包含"})
    print(f"[高] 交付版电话假一致: {int(m2.sum())}")
    dd.loc[m2].to_csv(f"{BASE}/准确性明细_殡葬_交付版电话假一致.csv", index=False, encoding="utf-8-sig")

    # page_phone 污染：号码字段里串进了机构名与地址
    txt = dd["页面电话"].astype(str).map(lambda x: re.sub(r"[\d\s\-—()（）+./,，、]", "", x))
    m3 = txt.str.len().ge(8)
    rows.append({"指标": "交付版：page_phone 混入机构名/地址文本", "数量": int(m3.sum()), "占比": 0.0,
                 "严重度": "中", "机器可修": "是", "判据说明": "去掉号码与分隔符后仍余 ≥8 个汉字"})
    print(f"[中] page_phone 文本污染: {int(m3.sum())}")
    dd.loc[m3].to_csv(f"{BASE}/准确性明细_殡葬_pagephone污染.csv", index=False, encoding="utf-8-sig")

# ============ C 空白可补 ============
m = city.eq("")
add("城市为空", m, "中", "否", "无城市无法归属", df, "城市空")

m = area.eq("")
add("区县为空", m, "中", "是", "多数地址里含区县名", df, "区县空")

m = addr.eq("")
add("地址为空", m, "中", "否", "无地址无法上门", df, "地址空")

m = df["价格信息"].eq("")
add("价格信息为空", m, "低", "否", "价格字段整体缺失", df, "价格空")


def parse_area(r):
    for n in CTY_BY.get((pstem(r["省份"]), r["城市"].strip()), []):
        if n and n in r["地址"]:
            return n
    return ""


hit = df.apply(parse_area, axis=1).ne("")
add("区县空但地址可解析（可补回）", area.eq("") & hit, "低", "是", "区划表 + 地址串匹配", df, "区县可补")

# ============ 汇总 ============
out = pd.DataFrame(rows)
out.to_csv(f"{BASE}/准确性审计_殡葬.csv", index=False, encoding="utf-8-sig")
tot = {k: int(v) for k, v in out.groupby("严重度")["数量"].sum().items()}
json.dump({"主表": SRC, "行数": len(df), "列数": df.shape[1],
           "按严重度合计": tot, "指标数": len(out)},
          open(f"{BASE}/准确性审计_殡葬.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)

print("\n=== 汇总 ===")
print(out[out["数量"] > 0].to_string(index=False))
print("\n按严重度合计", tot)
