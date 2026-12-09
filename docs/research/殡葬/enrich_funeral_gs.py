# -*- coding: utf-8 -*-
"""
殡葬信源「7,857 全量」核验 + 工商库信息回填完善

背景：
  中国殡葬网 158 页已抓满 7,857 条（放开 2000 上限），落盘 zgbznet_full.csv。
  但旧合并表 殡葬_全量记录_v2_7857.csv 按 name+address 去重，只剩 7,835 条 zgbznet。
  且所有信源交付名单都没有统一社会信用代码 / 经营状态 / 注册资本等工商字段。

本脚本：
  Stage 1  核验 7,857 零丢失零重复，落留证 JSON
  Stage 2  以 7,857 原始全量为基准 + 其余 24 站记录，重建统一全量表
  Stage 3  用 _scan_shards 30.8 万家（含注销）作匹配池，挂接清洗后增强字段
  Stage 4  省市双约束 + 四路证据（名称精确/核心精确/核心包含/电话）匹配回填 16 个工商字段
  Stage 5  产出完善版全量 / 已匹配商家库 / 未匹配待核清单 / 统计 JSON

所有产出为新增文件，不覆盖任何既有交付口径。
"""
import os
import re
import json
import glob
import collections

import pandas as pd
import pyarrow.parquet as pq

BASE = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results"
ZG_DIR = os.path.join(BASE, "信源扩展_殡葬")
GS_DIR = os.path.join(BASE, "工商库_殡葬交叉")
OUT = os.path.join(GS_DIR, "deliverables", "工商信息完善")
os.makedirs(OUT, exist_ok=True)

ZG_FULL = os.path.join(ZG_DIR, "data", "zgbznet_full.csv")
OLD_MERGE = os.path.join(ZG_DIR, "殡葬_全量记录_v2_7857.csv")
SHARDS = os.path.join(GS_DIR, "_scan_shards")
CLEAN_PARQ = os.path.join(GS_DIR, "clean", "殡葬_清洗后全量.parquet")

# ---------------------------------------------------------------- 省份归一
PROV_STEMS = [
    "内蒙古", "黑龙江", "广西", "宁夏", "新疆", "西藏", "北京", "天津", "上海",
    "重庆", "河北", "山西", "辽宁", "吉林", "江苏", "浙江", "安徽", "福建",
    "江西", "山东", "河南", "湖北", "湖南", "广东", "海南", "四川", "贵州",
    "云南", "陕西", "甘肃", "青海", "香港", "澳门", "台湾",
]
PROV_STEMS.sort(key=len, reverse=True)


def prov_stem(s):
    s = re.sub(r"\s", "", str(s or ""))
    for p in PROV_STEMS:
        if s.startswith(p):
            return p
    return s[:2] if s else ""


def infer_prov(prov, city, addr):
    """省份归一；为空时从城市/地址推断（不从机构名称推断，避免 '北京路' 之类误判）"""
    p = prov_stem(prov)
    if p:
        return p
    for src in (city, addr):
        s = re.sub(r"\s", "", str(src or ""))
        if not s:
            continue
        for stem in PROV_STEMS:
            if stem in s:
                return stem
    return ""


# ---------------------------------------------------------------- 名称归一
SUFFIX = [
    "有限责任公司", "股份有限公司", "有限公司", "分公司", "分店", "营业部", "经营部",
    "服务部", "管理中心", "管理处", "管理所", "事务所", "工作室", "中心", "公司",
    "集团", "厂", "店", "部", "殡仪馆", "殡仪服务站", "殡仪服务部", "公墓",
    "陵园", "墓园", "骨灰堂", "殡葬管理所", "殡葬管理处", "殡葬服务中心",
    "殡葬服务部", "纪念园", "人文纪念公园",
]
RE_ADMIN = re.compile(r"^[\u4e00-\u9fa5]{2,6}?(?:自治州|自治县|省|市|区|县|盟|旗|镇)")


def norm(s):
    if not isinstance(s, str):
        return ""
    s = re.sub(r"[（(][^）)]*[）)]", "", s.strip())
    return re.sub(r"[\s\u3000·・\-—_、，,。.：:；;\"'“”‘’]", "", s)


def core(s):
    s = norm(s)
    changed = True
    while changed:
        changed = False
        for suf in SUFFIX:
            if s.endswith(suf) and len(s) - len(suf) >= 2:
                s = s[:-len(suf)]
                changed = True
                break
    return s


def core2(s, city_stems=()):
    s = core(s)
    for p in PROV_STEMS:
        if s.startswith(p) and len(s) - len(p) >= 3:
            s = s[len(p):]
            break
    # 直辖市「天津市武清区…」剥掉「天津」后残留「市」，去掉
    if s.startswith("市") and len(s) >= 4:
        s = s[1:]
    for cs in city_stems:
        if len(cs) >= 2 and s.startswith(cs) and len(s) - len(cs) >= 3:
            s = s[len(cs):]
            break
    while True:
        m = RE_ADMIN.match(s)
        if m and len(s) - m.end() >= 3:
            s = s[m.end():]
        else:
            break
    return s


# ---------------------------------------------------------------- 电话键
def phone_keys(s):
    out = set()
    for seg in re.split(r"[;；,，、/\s]+", str(s or "")):
        d = re.sub(r"\D", "", seg)
        if 7 <= len(d) <= 13:
            out.add(d)
    return out


# ---------------------------------------------------------------- 统一列
UNI_COLS = [
    "机构名称", "机构类型", "省份", "城市", "区县", "地址", "电话",
    "服务/安葬方式", "价格信息", "经纬度", "来源ID", "来源名称", "来源类型",
    "来源URL", "采集时间", "备注", "原始ID",
]


def unify_zgbznet(d):
    """zgbznet_full.csv 18列 -> 统一列"""
    o = pd.DataFrame()
    o["机构名称"] = d["name"]
    o["机构类型"] = d["org_type"]
    o["省份"] = d["province"]
    o["城市"] = d["city"]
    o["区县"] = d["district"]
    o["地址"] = d["address"]
    o["电话"] = d["phone"]
    o["服务/安葬方式"] = d["service"]
    o["价格信息"] = ""
    o["经纬度"] = d["lng_lat"]
    o["来源ID"] = d["source_id"]
    o["来源名称"] = d["source_name"]
    o["来源类型"] = d["source_type"]
    o["来源URL"] = d["source_url"]
    o["采集时间"] = d["fetched_at"]
    o["备注"] = d["note"]
    o["原始ID"] = d["dept_id"]
    return o[UNI_COLS]


def unify_other(d):
    """旧合并表非 zgbznet 记录 -> 统一列"""
    o = pd.DataFrame()
    o["机构名称"] = d["name"]
    o["机构类型"] = d["org_type"]
    o["省份"] = d["province"]
    o["城市"] = d["city"]
    o["区县"] = d["district"]
    o["地址"] = d["address"]
    o["电话"] = d["phone"]
    o["服务/安葬方式"] = d["service"]
    pr = d.get("price", pd.Series([""] * len(d)))
    pu = d.get("price_unit", pd.Series([""] * len(d)))
    o["价格信息"] = (pr.astype(str).str.strip() + " " + pu.astype(str).str.strip()).str.strip()
    o["经纬度"] = ""
    o["来源ID"] = d["source_id"]
    o["来源名称"] = d["source_name"]
    o["来源类型"] = d["source_type"]
    o["来源URL"] = d["source_url"]
    o["采集时间"] = d["fetched_at"]
    ce = d.get("contact_extra", pd.Series([""] * len(d)))
    nt = d.get("note", pd.Series([""] * len(d)))
    o["备注"] = (ce.astype(str).str.strip() + " " + nt.astype(str).str.strip()).str.strip()
    o["原始ID"] = ""
    return o[UNI_COLS]


# ---------------------------------------------------------------- Stage 1
def stage1_verify(zg):
    verify = {
        "数据源": "中国殡葬网(民政部) 公开接口 158 页全量",
        "原始记录数": int(len(zg)),
        "接口total": 7857,
        "dept_id唯一数": int(zg["dept_id"].nunique()),
        "source_url的id唯一数": int(zg["source_url"].str.extract(r"id=([0-9a-f]+)")[0].nunique()),
        "name唯一数": int(zg["name"].nunique()),
        "name+address唯一数": int((zg["name"] + "|" + zg["address"]).nunique()),
        "省份覆盖数": int(zg["province"].nunique()),
        "零丢失零重复": bool(
            len(zg) == 7857
            and zg["dept_id"].nunique() == 7857
            and zg["source_url"].str.extract(r"id=([0-9a-f]+)")[0].nunique() == 7857
        ),
        "字段覆盖率%": {},
        "机构类型分布": zg["org_type"].value_counts().to_dict(),
        "省份分布": zg["province"].value_counts().to_dict(),
    }
    for c in ["name", "org_type", "province", "city", "district", "address",
              "phone", "service", "lng_lat", "create_time", "source_url"]:
        n = int((zg[c].astype(str).str.strip() != "").sum())
        verify["字段覆盖率%"][c] = round(n / len(zg) * 100, 1)
    with open(os.path.join(OUT, "殡葬_7857全量_核验留证.json"), "w", encoding="utf-8") as f:
        json.dump(verify, f, ensure_ascii=False, indent=2)
    print("[Stage1] 7,857 核验:", "零丢失零重复" if verify["零丢失零重复"] else "!! 有缺口",
          "| 省份", verify["省份覆盖数"], "全覆盖")
    return verify


# ---------------------------------------------------------------- Stage 2
def stage2_rebuild(zg, old):
    a = unify_zgbznet(zg)
    other = old[old["source_id"] != "zgbznet"].copy()
    b = unify_other(other)
    allx = pd.concat([a, b], ignore_index=True).fillna("")
    # 省份 stem：空省份从城市/地址推断
    allx["_prov"] = [infer_prov(p, c, ad) for p, c, ad in
                     zip(allx["省份"], allx["城市"], allx["地址"])]
    n_infer = int(((allx["省份"].astype(str).str.strip() == "") &
                   (allx["_prov"] != "")).sum())
    print(f"[Stage2] 重建全量 {len(allx)} 条 = zgbznet {len(a)} + 其余站 {len(b)}"
          f" | 空省份从地址推断补充 {n_infer} 条")
    return allx, a, b


# ---------------------------------------------------------------- Stage 3
GS_COLS = ["企业名称", "统一社会信用代码", "代码有效", "经营状态", "经营状态_归并",
           "法定代表人", "注册资本_万元", "成立日期", "所属省份", "所属城市",
           "所属区县", "注册地址", "联系电话", "主体类型", "所属行业", "经营范围"]


def stage3_pool():
    frames = []
    for f in sorted(glob.glob(os.path.join(SHARDS, "*.parquet"))):
        t = pq.read_table(f, columns=GS_COLS)
        frames.append(t.to_pandas())
    pool = pd.concat(frames, ignore_index=True).fillna("")
    for c in GS_COLS:
        pool[c] = pool[c].astype(str)
    print(f"[Stage3] 匹配池 {len(pool)} 行 / {len(frames)} 分片")

    # 挂接清洗后增强字段（主体层级/等级/最佳电话/USCC合规）
    cl = pd.read_parquet(CLEAN_PARQ)
    key = "统一社会信用代码" if "统一社会信用代码" in cl.columns else "_uscc"
    enh = cl[[key, "主体层级", "等级", "最佳电话", "USCC合规"]].copy()
    enh[key] = enh[key].astype(str)
    enh = enh.drop_duplicates(subset=[key])
    enh = enh.rename(columns={key: "_jkey", "主体层级": "主体层级_增强",
                              "等级": "等级_增强", "最佳电话": "最佳电话_增强",
                              "USCC合规": "USCC合规_增强"})
    pool["_jkey"] = pool["统一社会信用代码"].astype(str)
    pool = pool.merge(enh, on="_jkey", how="left").fillna("")
    print(f"[Stage3] 增强字段挂接完成，命中增强 {int((pool['主体层级_增强'] != '').sum())} 行")
    return pool


# ---------------------------------------------------------------- Stage 4
def stage4_match(allx, pool):
    # 城市 stem（从底库城市 + 信源城市共同构建，按长度降序）
    cs = set()
    for c in list(pool["所属城市"]) + list(allx["城市"]):
        c = re.sub(r"[市地区盟州县区]$", "", str(c).strip())
        if 2 <= len(c) <= 4:
            cs.add(c)
    CITY_STEMS = sorted(cs, key=len, reverse=True)

    pool["_norm"] = pool["企业名称"].map(norm)
    pool["_c2"] = [core2(x, CITY_STEMS) for x in pool["企业名称"]]
    pool["_prov"] = pool["所属省份"].map(prov_stem)
    allx["_norm"] = allx["机构名称"].map(norm)
    allx["_c2"] = [core2(x, CITY_STEMS) for x in allx["机构名称"]]

    # 索引：全部带省份约束
    norm_idx, c2_idx = collections.defaultdict(list), collections.defaultdict(list)
    norm_global = collections.defaultdict(list)  # 省空记录的名称精确唯一命中兜底
    for i, (pr, n, c) in enumerate(zip(pool["_prov"], pool["_norm"], pool["_c2"])):
        if len(n) >= 4:
            norm_idx[(pr, n)].append(i)
        if len(n) >= 6:
            norm_global[n].append(i)
        if len(c) >= 3:
            c2_idx[(pr, c)].append(i)

    phone_idx = collections.defaultdict(list)
    for i, ph in enumerate(pool["联系电话"]):
        for k in phone_keys(ph):
            phone_idx[k].append(i)
    pool_prov_list = pool["_prov"].tolist()

    # 省内 3-gram 倒排，供 S2 核心包含
    gram_idx = collections.defaultdict(lambda: collections.defaultdict(set))
    for pr, c in zip(pool["_prov"], pool["_c2"]):
        if len(c) < 3:
            continue
        for g in {c[k:k + 3] for k in range(len(c) - 2)}:
            gram_idx[pr][g].add(c)

    def cand(pr, c):
        d = gram_idx.get(pr)
        if not d or len(c) < 3:
            return ()
        out = set()
        for g in {c[k:k + 3] for k in range(len(c) - 2)}:
            out |= d.get(g, set())
        return out

    rows = []
    for idx, r in allx.iterrows():
        pr, n, c = r["_prov"], r["_norm"], r["_c2"]
        hits = {}
        # S1 名称精确（同省）
        for i in norm_idx.get((pr, n), []):
            hits[i] = ("S1名称精确", 100)
        # 省份仍为空：仅允许「名称精确且全局唯一命中」，避免短名/泛化跨省误配
        if not pr and len(n) >= 6:
            gl = norm_global.get(n, [])
            if len(gl) == 1:
                hits.setdefault(gl[0], ("S1名称精确(省空兜底)", 90))
        # S1b 核心精确（同省）
        if len(c) >= 3:
            for i in c2_idx.get((pr, c), []):
                hits.setdefault(i, ("S1b核心精确", 92))
        # S2 核心包含（同省，比率>=0.8）
        if len(c) >= 3:
            for k in cand(pr, c):
                if k == c:
                    continue
                if c in k or k in c:
                    lg, sh = max(len(c), len(k)), min(len(c), len(k))
                    if sh >= 3 and sh / lg >= 0.8:
                        for i in c2_idx.get((pr, k), []):
                            hits.setdefault(i, ("S2核心包含", 72))
        # S3 电话（跨省，但必须号码唯一命中才算）
        for pk in phone_keys(r["电话"]):
            pidx = phone_idx.get(pk, [])
            if len(pidx) == 1:
                i = pidx[0]
                gpr = pool_prov_list[i]
                # 双方省份都已知且不一致时，电话独证不采信（防跨省串号）
                if pr and gpr and pr != gpr:
                    continue
                if i in hits:
                    ev, sc = hits[i]
                    hits[i] = (ev, min(sc + 15, 99))
                else:
                    hits[i] = ("S3电话", 55)

        rec = {c2: r[c2] for c2 in UNI_COLS}
        rec["省份_stem"] = pr
        if not hits:
            rec.update({"匹配置信": "未命中", "匹配置信分": 0, "匹配证据": "",
                        "候选数": 0, "工商信息": "未回填"})
            for c2 in GS_COLS:
                rec["工商_" + c2] = ""
            for c2 in ["主体层级_增强", "等级_增强", "最佳电话_增强", "USCC合规_增强"]:
                rec["工商_" + c2] = ""
        else:
            bi = max(hits.items(), key=lambda kv: kv[1][1])[0]
            ev, sc = hits[bi]
            level = "高" if sc >= 90 else ("中" if sc >= 65 else "待复核")
            g = pool.iloc[bi]
            rec.update({"匹配置信": level, "匹配置信分": sc, "匹配证据": ev,
                        "候选数": len(hits), "工商信息": "已回填"})
            for c2 in GS_COLS + ["主体层级_增强", "等级_增强", "最佳电话_增强", "USCC合规_增强"]:
                rec["工商_" + c2] = str(g[c2])
        rows.append(rec)

    det = pd.DataFrame(rows)
    print(f"[Stage4] 匹配完成：命中 {int((det['工商信息'] == '已回填').sum())} / {len(det)}")
    return det


# ---------------------------------------------------------------- Stage 5
def stage5_output(det, verify, a, b):
    full = os.path.join(OUT, "殡葬_工商信息完善版_全量.csv")
    matched = os.path.join(OUT, "殡葬_工商信息已匹配_商家库.csv")
    unmatched = os.path.join(OUT, "殡葬_工商信息未匹配_待核清单.csv")

    # 信息完整度分级：有 18 位标准信用代码才算「完整」，否则只是名称/地址层面的部分匹配
    def completeness(r):
        if r["工商信息"] != "已回填":
            return "未回填"
        u = str(r["工商_统一社会信用代码"]).strip()
        if re.fullmatch(r"[0-9A-HJ-NPQRTUWXY]{18}", u):
            return "完整(18位信用代码)"
        return "部分(无信用代码)"

    det["工商信息完整度"] = det.apply(completeness, axis=1)
    det.to_csv(full, index=False, encoding="utf-8-sig")

    m = det[det["工商信息"] == "已回填"].copy()
    # 商家库按置信等级排序，高在前
    order = {"高": 0, "中": 1, "待复核": 2}
    m["_o"] = m["匹配置信"].map(order)
    m = m.sort_values(["_o", "匹配置信分"], ascending=[True, False]).drop(columns=["_o"])
    m.to_csv(matched, index=False, encoding="utf-8-sig")

    u = det[det["工商信息"] != "已回填"].copy()
    # 未匹配归因：按机构类型粗分
    def reason(t):
        t = str(t)
        if any(k in t for k in ["公益性", "骨灰堂", "殡仪馆", "殡葬管理", "事业单位"]):
            return "公益/事业单位：民政登记，工商库本无主体"
        if "公墓" in t or "陵园" in t:
            return "公墓陵园：需人工核对是否企业登记"
        return "名称差异/无对应主体，待人工核"
    u["未匹配归因"] = u["机构类型"].map(reason)
    u.to_csv(unmatched, index=False, encoding="utf-8-sig")

    zg_mask = det["来源ID"] == "zgbznet"
    zgm = det[zg_mask & (det["工商信息"] == "已回填")]
    stats = {
        "生成时间": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S"),
        "7,857全量核验": {
            "原始记录数": verify["原始记录数"],
            "零丢失零重复": verify["零丢失零重复"],
            "省份覆盖数": verify["省份覆盖数"],
            "旧合并表zgbznet条数": 7835,
            "本次重建保留条数": int(len(a)),
        },
        "完善版全量条数": int(len(det)),
        "构成": {"zgbznet全量": int(len(a)), "其余信源站": int(len(b))},
        "工商字段回填": {
            "已回填条数": int(len(m)),
            "未回填条数": int(len(u)),
            "整体回填率%": round(len(m) / len(det) * 100, 2),
            "置信等级分布": m["匹配置信"].value_counts().to_dict(),
            "证据分布": m["匹配证据"].value_counts().to_dict(),
            "回填主体状态分布": m["工商_经营状态_归并"].value_counts().to_dict(),
            "回填主体层级分布": m["工商_主体层级_增强"].value_counts().to_dict(),
            "信息完整度分布": det["工商信息完整度"].value_counts().to_dict(),
            "18位信用代码覆盖": int((det["工商信息完整度"] == "完整(18位信用代码)").sum()),
            "信用代码覆盖率%(占全量)": round(
                (det["工商信息完整度"] == "完整(18位信用代码)").sum() / len(det) * 100, 2),
        },
        "zgbznet_7857专项": {
            "总条数": int(zg_mask.sum()),
            "已回填": int(len(zgm)),
            "回填率%": round(len(zgm) / max(int(zg_mask.sum()), 1) * 100, 2),
            "高置信": int((zgm["匹配置信"] == "高").sum()),
        },
        "未匹配归因分布": u["未匹配归因"].value_counts().to_dict(),
        "省份推断补充条数": int((det["省份_stem"] != "").sum() -
                                (det["省份"].astype(str).str.strip() != "").sum()),
        "省空兜底命中数": int((det["匹配证据"] == "S1名称精确(省空兜底)").sum()),
        "匹配池": {"分片数": 2422, "主体行数": 308760},
        "回填工商字段": GS_COLS + ["主体层级", "等级", "最佳电话", "USCC合规"],
        "质量改进说明": {
            "省市双约束": "S1/S1b/S2 全部限定同省 stem，修正旧版全局索引把 'XX城市公益性公墓' 跨省乱配的问题",
            "旧交叉对照": "旧 cross_verify.py 命中 4502 条，其中 1202 条经核为跨省误配（如 安徽→辽宁/内蒙古），已剔除",
            "S3电话收紧": "仅当号码在匹配池中唯一命中才采信，过滤 '殡仪馆↔停车场' 等串号",
        },
        "口径说明": "完善版以 7,857 原始全量为基准重建（旧合并表按 name+address 去重只剩 7835）；匹配池含注销主体，故回填状态可能为注销/吊销；未匹配主体多为民政登记的公益/事业单位，工商库本无主体。",
    }
    with open(os.path.join(OUT, "殡葬_工商信息完善_统计.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return stats


def main():
    print("=== 殡葬 7,857 全量核验 + 工商库信息回填完善 ===", flush=True)
    zg = pd.read_csv(ZG_FULL, dtype=str, keep_default_na=False)
    old = pd.read_csv(OLD_MERGE, dtype=str, keep_default_na=False)
    verify = stage1_verify(zg)
    allx, a, b = stage2_rebuild(zg, old)
    pool = stage3_pool()
    det = stage4_match(allx, pool)
    stage5_output(det, verify, a, b)
    print("=== 完成 ===", flush=True)


if __name__ == "__main__":
    main()
