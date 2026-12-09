# -*- coding: utf-8 -*-
"""殡葬数据准确性修复 v1 → v2

改动全部留痕（新增溯源列 + 修复日志），不静默改值。
不修改任何源文件；输出到 results/殡葬_准确性v2/。

修复 6 类：
  1 省份写法归一（山东/山东省 → 山东）
  2 区县回填（地址解析，民政局区划表）
  3 城市回填（地址解析）与补「市」后缀
  4 工商误配 158 条整体清空（原始证据留痕）
  5 page_phone 改名「页面原文」（该列 97.9% 混入机构名与地址）
  6 区县层级占位（市本级/本市名）置空 + 整行错位标记

用法：python fix_funeral_v2.py
"""
import os
import re
import json
import pandas as pd

BASE = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/殡葬_准确性v2"
SRC_FULL = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/工商库_殡葬交叉/deliverables/工商信息完善/殡葬_工商信息完善版_全量.csv"
SRC_DELL = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/工商库_殡葬交叉/deliverables/殡葬_名单_状态核验交付版.csv"
DIV = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/工商库_政府目录/data/行政区划_省市区县_民政部快照.csv"
AUD = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/殡葬_准确性v1/准确性明细_殡葬_工商误配_强.csv"

os.makedirs(BASE, exist_ok=True)
log = []


def note(item, n, why):
    log.append({"修复项": item, "条数": int(n), "说明": why})
    print(f"  · {item}: {n}（{why}）")


# ---------- 参考表 ----------
dv = pd.read_csv(DIV, dtype=str).dropna(subset=["层级", "名称"])
SUF = ("生产建设兵团", "特别行政区", "自治区", "维吾尔", "壮族", "回族", "省", "市")


def pstem(s):
    s = str(s).strip()
    if "兵团" in s:
        return "新疆兵团"
    ch = True
    while ch:
        ch = False
        for suf in SUF:
            if s.endswith(suf) and len(s) > len(suf):
                s, ch = s[: -len(suf)], True
    return s


PROV_STEM_ALL = {pstem(x) for x in dv.loc[dv["层级"] == "省", "名称"]}
CITY_BY = {}
for lvl, p, c, n in zip(dv["层级"], dv["省"].fillna(""), dv["市"].fillna(""), dv["名称"]):
    if lvl == "市":
        CITY_BY.setdefault(pstem(p), []).append(str(n).strip())
    if lvl == "县":
        CITY_BY.setdefault(pstem(p), []).append(str(n).strip())
CTY_BY = {}
for lvl, p, c, n in zip(dv["层级"], dv["省"].fillna(""), dv["市"].fillna(""), dv["名称"]):
    if lvl == "县":
        CTY_BY.setdefault((pstem(p), str(c).strip()), []).append(str(n).strip())
CITY_PROV = {}
for lvl, p, n in zip(dv["层级"], dv["省"].fillna(""), dv["名称"]):
    if lvl == "市":
        CITY_PROV.setdefault(pstem(p), []).append(str(n).strip())

# ---------- 全量 ----------
df = pd.read_csv(SRC_FULL, dtype=str, low_memory=False).fillna("")
print(f"全量 {len(df)} 行 / {df.shape[1]} 列")

# 1 省份写法归一
df["省份_原"] = df["省份"]
df["省份"] = df["省份"].map(lambda x: pstem(x) if x else x)
n = int((df["省份"] != df["省份_原"]).sum())
note("省份写法归一", n, "山东省/江苏/广西壮族 → 统一为省级简称")

# 1.5 省份回填：地址开头写明了省（「新疆乌鲁木齐」「北京通州」）
PROV_NAMES = sorted(PROV_STEM_ALL, key=len, reverse=True)


def fill_prov(addr):
    head = str(addr)[:12]
    pos, best = None, ""
    for p in PROV_NAMES:
        i = head.find(p)
        if i >= 0 and (pos is None or i < pos):
            pos, best = i, p
    return best


_m_pe = df["省份"].str.strip().eq("")
df.loc[_m_pe, "省份"] = df.loc[_m_pe, "地址"].map(fill_prov)
note("省份回填（地址前缀）", int(_m_pe.sum() - df["省份"].str.strip().eq("").sum()), "地址开头 12 字内的省名")

# 2/3 区县与城市回填
df["区县_原"] = df["区县"]
df["城市_原"] = df["城市"]


AREA2CITY = {(p, n): c for (p, c), ns in CTY_BY.items() for n in ns}


def fill_area(r):
    p, c = pstem(r["省份"]), r["城市"].strip()
    if not p:
        return ""
    # 城市字段写的是区名（北京朝阳区/天津宝坻区），层级压缩 → 区县即该区
    if c and (p, c) in AREA2CITY:
        return c
    pool = CTY_BY.get((p, c), [])
    if not pool:
        for (pp, cc), ns in CTY_BY.items():
            if pp == p and c in ns:
                return c
        return ""
    for x in pool:
        if x and x in r["地址"]:
            return x
    return ""


def fill_city(r):
    p = pstem(r["省份"])
    if r["城市"].strip():
        return r["城市"].strip()
    a = str(r["地址"])
    best, pos = "", None
    for c in CITY_PROV.get(p, []):
        for cand in (c, c[:-1] if c.endswith("市") and len(c) > 2 else ""):
            if not cand:
                continue
            i = a.find(cand)
            if i >= 0 and (pos is None or i < pos):
                pos, best = i, c
    return best


m_city_empty = df["城市"].str.strip().eq("")
df.loc[m_city_empty, "城市"] = df.loc[m_city_empty].apply(fill_city, axis=1)
note("城市回填（地址解析）", int(m_city_empty.sum() - df["城市"].str.strip().eq("").sum()), "地址里的地级市名")

m_area_empty = df["区县"].str.strip().eq("")
df.loc[m_area_empty, "区县"] = df.loc[m_area_empty].apply(fill_area, axis=1)
df["区县来源"] = "原值"
df.loc[m_area_empty & df["区县"].str.strip().ne(""), "区县来源"] = "地址解析"
note("区县回填（地址解析）", int((df["区县来源"] == "地址解析").sum()), "区划表 + 地址串匹配")

# 区县层级占位置空
_a, _c = df["区县"].str.strip(), df["城市"].str.strip()
PLACE = _a.isin(["市本级", "市辖区", "县", "城区", "郊区"]) | (_a.ne("") & _c.ne("") & _a.eq(_c))
df.loc[PLACE, "区县"] = ""
df.loc[PLACE, "区县来源"] = "占位置空"
note("区县层级占位置空", int(PLACE.sum()), "「市本级」「大庆市」不是区县名")

# 城市补「市」后缀（本体在区划表里才补）
def fix_city_suffix(r):
    c, p = r["城市"].strip(), pstem(r["省份"])
    if not c or c.endswith(("市", "盟", "地区", "自治州", "区", "县")):
        return c
    pool = CITY_PROV.get(p, [])
    for cand in (c + "市", c + "地区", c + "盟", c + "自治州"):
        if cand in pool:
            return cand
    return c


df["城市"] = df.apply(fix_city_suffix, axis=1)
note("城市补「市」后缀", int((df["城市"] != df["城市_原"]).sum()
                          - int(m_city_empty.sum() - df["城市"].str.strip().eq("").sum())),
     "合肥 → 合肥市")

# 4 工商误配清空
GH_COLS = [c for c in df.columns if c.startswith("工商_") and c not in ("工商_原始证据",)]
if "工商信息完整度" in df.columns:
    GH_COLS.append("工商信息完整度")
df["工商匹配判定"] = "未回填"
df.loc[df["工商信息"].eq("已回填"), "工商匹配判定"] = "可信"
df["工商_原始证据"] = ""

AUD2 = AUD.replace("工商误配_强", "城市与工商冲突")
_bads = [pd.read_csv(f, dtype=str, low_memory=False) for f in (AUD, AUD2) if os.path.exists(f)]
if _bads:
    bad = pd.concat(_bads, ignore_index=True).drop_duplicates(subset=["机构名称", "来源ID"])
    key = bad["机构名称"].fillna("") + "|" + bad["来源ID"].fillna("")
    df["_k"] = df["机构名称"].fillna("") + "|" + df["来源ID"].fillna("")
    m_bad = df["_k"].isin(set(key))

    # 例外：工商主体名与机构名一字不差（忽略括号补充说明）→ 同一法人。
    # 此时市字段不符属「工商侧城市字段错/占位」，不是挂错主体，保住工商信息。
    def _nkey(s):
        return re.sub(r"[（(][^）)]*[）)]", "", str(s)).replace(" ", "").strip()

    _same = df["机构名称"].map(_nkey).eq(df["工商_企业名称"].map(_nkey))
    _same &= df["工商_企业名称"].astype(str).str.strip().ne("")
    n_rescue = int((m_bad & _same).sum())
    m_bad = m_bad & ~_same
    df.loc[m_bad, "工商_原始证据"] = (
        "原匹配:" + df.loc[m_bad, "工商_企业名称"].fillna("") +
        "|" + df.loc[m_bad, "工商_所属城市"].fillna("") +
        "|证据:" + df.loc[m_bad, "匹配证据"].fillna(""))
    for c in GH_COLS:
        df.loc[m_bad, c] = ""
    df.loc[m_bad, "工商信息"] = "误配已清空"
    df.loc[m_bad, "工商匹配判定"] = "误配已清空"
    note("工商跨市误配清空", int(m_bad.sum()), "机构名/地址的市 ≠ 回填主体的市，证据留痕")
    df.drop(columns=["_k"], inplace=True)

# 5 page_phone 改名
if "page_phone" in df.columns:
    df.rename(columns={"page_phone": "页面原文"}, inplace=True)
    note("page_phone → 页面原文", 1, "97.9% 行混入机构名与地址，避免下游当电话用")

# 6 整行错位标记（机构名是电话 / 城市是区县名）
PHONE_NAME = df["机构名称"].str.fullmatch(r"[\d\-()（）]{7,}")
SHIFT = PHONE_NAME | (df["城市"].str.strip().str.fullmatch(r"[\d\-()（）]{7,}"))
df["行完整性问题"] = ""
df.loc[SHIFT, "行完整性问题"] = "字段错位：名称/城市/区县与内容不对应，需回原页面重采"
note("整行字段错位标记", int(SHIFT.sum()), "机构名或城市列是电话号码，源自某站解析错位")

# 号码类型
dig = df["电话"].str.replace(r"[^\d,，、;； ]", "", regex=True).str.split(r"[,，、;； ]").str[0]
df["号码类型"] = "无号"
df.loc[dig.str.fullmatch(r"1[3-9]\d{9}"), "号码类型"] = "手机"
df.loc[dig.str.fullmatch(r"0\d{9,11}"), "号码类型"] = "固话"
df.loc[dig.str.fullmatch(r"(400|800)\d{7}"), "号码类型"] = "400/800"
df.loc[dig.str.fullmatch(r"\d{3,6}"), "号码类型"] = "服务短号"
df.loc[dig.ne("") & df["号码类型"].eq("无号"), "号码类型"] = "格式异常"
note("号码类型标注", int((df["号码类型"] == "格式异常").sum()), "手机/固话/400/短号/异常五档")

out_full = f"{BASE}/殡葬_全量_v2.csv"
df.to_csv(out_full, index=False, encoding="utf-8-sig")
print(f"  → {out_full}（{len(df)} 行 / {df.shape[1]} 列）")

# ---------- 交付版 ----------
dd = pd.read_csv(SRC_DELL, dtype=str, low_memory=False).fillna("")
dd["省份"] = dd["省份"].map(lambda x: pstem(x) if x else x)
dd["区县_原"] = dd["区县"]
dd["城市_原"] = dd["城市"]
m = dd["区县"].str.strip().eq("")
dd.loc[m, "区县"] = dd.loc[m].apply(fill_area, axis=1)
dd["区县来源"] = "原值"
dd.loc[m & dd["区县"].str.strip().ne(""), "区县来源"] = "地址解析"
m = dd["城市"].str.strip().eq("")
dd.loc[m, "城市"] = dd.loc[m].apply(fill_city, axis=1)
dd["城市"] = dd.apply(fix_city_suffix, axis=1)
if "page_phone" in dd.columns:
    dd.rename(columns={"page_phone": "页面原文"}, inplace=True)
ddig = dd["电话_主号"].str.replace(r"\D", "", regex=True)
dd["号码类型"] = "无号"
dd.loc[ddig.str.fullmatch(r"1[3-9]\d{9}"), "号码类型"] = "手机"
dd.loc[ddig.str.fullmatch(r"0\d{9,11}"), "号码类型"] = "固话"
dd.loc[ddig.str.fullmatch(r"(400|800)\d{7}"), "号码类型"] = "400/800"
dd.loc[ddig.str.fullmatch(r"\d{3,6}"), "号码类型"] = "服务短号"
dd.loc[ddig.ne("") & dd["号码类型"].eq("无号"), "号码类型"] = "格式异常"

out_dell = f"{BASE}/殡葬_交付版_v2.csv"
dd.to_csv(out_dell, index=False, encoding="utf-8-sig")
print(f"  → {out_dell}（{len(dd)} 行 / {dd.shape[1]} 列）")

pd.DataFrame(log).to_csv(f"{BASE}/修复日志_v2.csv", index=False, encoding="utf-8-sig")
json.dump({"全量": {"行": len(df), "列": df.shape[1]},
           "交付版": {"行": len(dd), "列": dd.shape[1]},
           "区县覆盖_全量": round(df["区县"].str.strip().ne("").mean() * 100, 2),
           "区县覆盖_交付版": round(dd["区县"].str.strip().ne("").mean() * 100, 2),
           "工商回填_清空后": int(df["工商信息"].eq("已回填").sum()),
           "工商误配_已清": int(df["工商信息"].eq("误配已清空").sum())},
          open(f"{BASE}/修复汇总_v2.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("\n=== 修复汇总 ===")
print(open(f"{BASE}/修复汇总_v2.json", encoding="utf-8").read())
