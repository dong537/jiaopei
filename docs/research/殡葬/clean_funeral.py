# -*- coding: utf-8 -*-
"""殡葬子集清洗：去重 → 主体分层 → 字段质量校验 → 可用度评级"""
import os, re, glob, json
import pandas as pd
import pyarrow.parquet as pq

BASE = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/工商库_殡葬交叉"
SRC = os.path.join(BASE, "_scan_shards")
OUT = os.path.join(BASE, "clean")
os.makedirs(OUT, exist_ok=True)

# ---------- GB32100-2015 统一社会信用代码校验 ----------
USCC_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
USCC_W = [1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28]


def uscc_ok(code):
    if not isinstance(code, str) or len(code) != 18:
        return False
    code = code.upper()
    if any(c not in USCC_CHARS for c in code):
        return False
    s = sum(USCC_CHARS.index(code[i]) * USCC_W[i] for i in range(17))
    return USCC_CHARS[(31 - s % 31) % 31] == code[17]


# ---------- 联系电话校验 ----------
RE_MOBILE = re.compile(r"^1[3-9]\d{9}$")
RE_TEL = re.compile(r"^0\d{2,3}-?\d{7,8}(-\d{1,6})?$")
RE_400 = re.compile(r"^[48]00-?\d{3}-?\d{4}$")


def phone_score(raw):
    """返回 (最佳号码, 等级分 0-2)"""
    if not isinstance(raw, str) or not raw.strip():
        return "", 0
    parts = re.split(r"[;；,，/、\s]+", raw.strip())
    best, best_s = "", 0
    for p in parts:
        p = p.strip()
        if not p:
            continue
        d = re.sub(r"[^\d\-]", "", p)
        if RE_MOBILE.match(d.replace("-", "")):
            if best_s < 2:
                best, best_s = d, 2
        elif RE_400.match(d):
            if best_s < 2:
                best, best_s = d, 2
        elif RE_TEL.match(d):
            if best_s < 2:
                best, best_s = d, 1
        else:
            if best_s < 1 and 7 <= len(d.replace("-", "")) <= 12:
                best, best_s = d, 1
    return best, best_s


# ---------- 主体分层 ----------
# L1 核心殡葬设施与服务
RE_L1_NAME = re.compile(r"殡仪|殡葬服务|殡殓|火化|公墓|陵园|墓园|骨灰堂|墓地管理|安葬|殡改|殡葬管理|生命纪念|纪念园")
RE_L1_SCOPE = re.compile(r"(殡仪服务|殡葬服务|遗体|火化|骨灰|公墓|陵园|墓穴|安葬服务|殡殓|守灵|告别厅)")
# L2 殡葬用品制造与销售
RE_L2 = re.compile(r"寿衣|骨灰盒|花圈|香烛|祭祀用品|殡葬用品|纸钱|冥币|墓碑|石雕|棺|骨灰盒|丧葬用品|殡仪用品")
# L3 泛相关：主体名称无殡葬特征，仅在经营范围中偶现
INDIV = "个体工商户"
BAD_STATUS = {"注销", "吊销"}


def tier_of(name, scope, ind):
    n = name or ""
    s = scope or ""
    if RE_L1_NAME.search(n):
        return "L1a名称级核心"
    if RE_L1_SCOPE.search(s) and not re.search(r"礼品|百货|日用杂品|服装|鞋|建材|五金|文具", n):
        return "L1b经营范围级相关"
    if RE_L2.search(n) or RE_L2.search(s):
        return "L2殡葬用品产销"
    return "L3泛相关"


def main():
    fs = sorted(glob.glob(os.path.join(SRC, "*.parquet")))
    df = pd.concat([pq.read_table(f).to_pandas() for f in fs], ignore_index=True)
    raw_n = len(df)
    print("raw", raw_n, flush=True)

    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].astype(str).str.strip().replace({"nan": "", "None": ""})

    # 去重：优先 USCC
    code = df["统一社会信用代码"].fillna("").astype(str).str.upper().str.strip()
    df["_uscc"] = code
    has_code = code.str.len() == 18
    df["_key"] = code.where(has_code, df["企业名称"] + "|" + df["所属省份"])
    before = len(df)
    df = df.drop_duplicates(subset=["_key"], keep="first").reset_index(drop=True)
    dup_n = before - len(df)

    df["主体层级"] = [tier_of(n, s, i) for n, s, i in
                  zip(df["企业名称"], df["经营范围"], df["主体类型"])]

    # USCC 校验
    df["USCC合规"] = [uscc_ok(c) for c in df["统一社会信用代码"]]
    # 电话
    ps = [phone_score(x) for x in df["联系电话"]]
    df["最佳电话"] = [a for a, _ in ps]
    df["电话分"] = [b for _, b in ps]
    # 地址完整性
    def addr_ok(r):
        a = r["注册地址"]
        if not a or len(a) < 8:
            return 0
        p, c = r["所属省份"], r["所属城市"]
        if p and c and (p[:2] in a or c[:2] in a):
            return 2
        return 1 if len(a) >= 12 else 0
    df["地址分"] = df.apply(addr_ok, axis=1)
    # 日期
    df["成立年"] = pd.to_numeric(df["成立日期"].astype(str).str[:4], errors="coerce")
    df["日期分"] = ((df["成立年"] >= 1980) & (df["成立年"] <= 2026)).astype(int)
    # 注册资本
    df["注册资本_万元"] = pd.to_numeric(df["注册资本_万元"], errors="coerce")
    df["资本分"] = (df["注册资本_万元"] > 0).astype(int)
    # 存续
    df["存续"] = ~df["经营状态_归并"].isin(BAD_STATUS)

    # 可用度 0-10
    df["可用度"] = (df["USCC合规"].astype(int) * 2 + df["电话分"] + df["地址分"]
                 + df["日期分"] + df["资本分"] + df["存续"].astype(int) * 2)
    df["等级"] = pd.cut(df["可用度"], bins=[-1, 4, 6, 8, 10],
                     labels=["D", "C", "B", "A"]).astype(str)

    df = df.drop(columns=["_key"])
    df.to_parquet(os.path.join(OUT, "殡葬_清洗后全量.parquet"), index=False, compression="zstd")
    # A/B 级（可直接商用）
    ab = df[df["等级"].isin(["A", "B"]) & df["存续"]]
    ab.to_csv(os.path.join(OUT, "殡葬_清洗后_AB级存续.csv"), index=False, encoding="utf-8-sig")
    # L1 核心（商家库骨架）
    l1 = df[df["主体层级"].isin(["L1a名称级核心","L1b经营范围级相关"]) & df["存续"]]
    l1.to_csv(os.path.join(OUT, "殡葬_L1核心主体_存续.csv"), index=False, encoding="utf-8-sig")

    # 黄金客户层：名称级核心 + 有限责任/股份 + 注册资本>=100万 + 存续
    gold = df[(df["主体层级"] == "L1a名称级核心") & df["存续"]
              & df["主体类型"].str.contains("有限责任|股份", na=False)
              & (df["注册资本_万元"] >= 100)]
    gcols = ["企业名称","统一社会信用代码","经营状态_归并","法定代表人","注册资本_万元","成立年",
             "所属省份","所属城市","所属区县","注册地址","最佳电话","主体类型","所属行业","等级","可用度"]
    gold.sort_values("注册资本_万元", ascending=False)[gcols].to_csv(
        os.path.join(OUT, "殡葬_黄金客户层.csv"), index=False, encoding="utf-8-sig")

    stats = {
        "原始行数": raw_n, "去重删除": dup_n, "去重后": len(df),
        "层级分布": df["主体层级"].value_counts().to_dict(),
        "状态分布": df["经营状态_归并"].value_counts().to_dict(),
        "等级分布": df["等级"].value_counts().to_dict(),
        "USCC合规率": round(df["USCC合规"].mean() * 100, 2),
        "有可用电话率": round((df["电话分"] > 0).mean() * 100, 2),
        "手机或400占比": round((df["电话分"] == 2).mean() * 100, 2),
        "地址完整率": round((df["地址分"] == 2).mean() * 100, 2),
        "注册资本填写率": round(df["资本分"].mean() * 100, 2),
        "AB级存续行数": len(ab),
        "L1全部存续行数": len(l1),
        "黄金客户层行数": len(gold),
        "黄金层有电话": int((gold["电话分"] > 0).sum()),
    }
    with open(os.path.join(OUT, "清洗统计.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
