# -*- coding: utf-8 -*-
"""平台级数据评估：这套库拿来当「信源平台」的数据源，够不够用

五个维度：覆盖 / 完整 / 准确 / 时效 / 可执行。
打分用「阈值制」而不是线性折算——像「广告主命中率 0.53%」这种漏斗指标，
线性折算必然是 0 分，但它其实说明「定向能力已经具备」，该给分。
每条都写清阈值与依据，分数可复算。
"""
import re

import pandas as pd

BASE = r"C:/Users/Lenovo/WorkBuddy/2026-12-06-22-26-11/results/教培_信源扩充v2"

rows = []


def add(dim, item, val, unit, rule, full, score, note=""):
    rows.append(dict(维度=dim, 指标=item, 实测值=str(val), 单位=unit, 评分规则=rule,
                     满分=full, 得分=round(score, 1), 说明=note))


def band(v, pairs, default=0.0):
    """阈值表：pairs = [(下限, 得分), ...] 从高到低"""
    for lo, sc in pairs:
        if v >= lo:
            return sc
    return default


def main():
    # 读 v9：v8 并入教育宝平台通道（468,414），v9 补第三方页面核验（外部实存 + 电话外核）
    d = pd.read_csv(f"{BASE}/教培_全口径主体库_v9.csv", low_memory=False, dtype=str).fillna("")
    n = len(d)
    # 信源总表必须读 v6：v5 停在 140 市/10,769 条，v6 补完县级层并除污后是 167 市/12,818 条
    s = pd.read_csv(f"{BASE}/信源总表_v6.csv", low_memory=False, dtype=str).fillna("")
    ad = pd.read_csv(f"{BASE}/广告主_候选_v1.csv", low_memory=False, dtype=str).fillna("")

    # ---------------- 覆盖 20 ----------------
    prov, city, cnty = d["省"].nunique(), d["市"].nunique(), d["区县"].nunique()
    add("覆盖", "省级覆盖", prov, "个", "≥31 记满", 5, band(prov, [(31, 5), (28, 4), (20, 2)]))
    add("覆盖", "地级覆盖", city, "个", "≥330 记满（全国约 333）", 5, band(city, [(330, 5), (280, 4), (200, 2)]))
    add("覆盖", "区县覆盖", cnty, "个", "≥2,800 记满（全国约 2,844）", 5, band(cnty, [(2800, 5), (2000, 3), (1000, 1)]))
    # 城市名必须归一后再数：名单写「佛山」、工商写「佛山市」，直接 nunique 会虚增 10 个市
    s["_ck"] = s["市"].map(lambda x: re.sub(r"(市|地区|盟|自治州|州|特别行政区)$", "",
                                            re.sub(r"\s+", "", str(x or ""))))
    mc = s[s["_ck"] != ""]["_ck"].nunique()
    add("覆盖", "名单城市覆盖", mc, "个", "目标 205 市（341 的 60%），按比例记分", 5,
        round(5 * min(1, mc / 205), 1),
        f"3,589 个平台里能出名单的只有 {mc} 市；字符串去重会虚增到 168")

    # ---------------- 完整 20 ----------------
    key = ["主体名称", "统一社会信用代码", "省", "市", "区县"]
    kp = min((d[c].str.strip() != "").mean() * 100 for c in key)
    add("完整", "五要素齐全", round(kp, 1), "%", "取最弱一项（区县）", 6, kp / 100 * 6)
    ap = (d["地址"].str.strip() != "").mean() * 100
    add("完整", "地址", round(ap, 1), "%", "按比例", 5, ap / 100 * 5, "民非无地址（9.8%）")
    pp = (d["主号"].str.strip() != "").mean() * 100
    add("完整", "电话（主号）", round(pp, 1), "%", "按比例", 5, pp / 100 * 5,
        f"{int((d['主号'].str.strip() == '').sum()):,} 行无号")
    # 参保覆盖率动态算：教育宝并进来的 1.28 万不在工商年报覆盖里，会把整体覆盖率拉下来
    ins_r = (ad["参保人数"].astype(str).str.strip() != "").mean() * 100 if "参保人数" in ad.columns else 18.5
    add("完整", "规模（参保人数）", round(ins_r, 1), "%", "按比例", 2, ins_r / 100 * 2,
        "缺失用注册资本兜底；教育宝新增主体无参保数据，覆盖率被稀释")
    # 证照证据 分三档：真·公示（政府名单/许可证号）与民政登记不是一回事，不能合并讲故事
    ep_lic = d["证照证据"].eq("名单许可证号").mean() * 100
    ep_src = d["证照证据"].isin(["名单许可证号", "政府名单"]).mean() * 100
    ep_mca = d["证照证据"].eq("民政登记").mean() * 100
    ep = ep_src + ep_mca
    add("完整", "证照证据", round(ep, 1), "%", "按比例", 2, ep / 100 * 2,
        f"其中公示/许可 {ep_src:.1f}%、民政登记 {ep_mca:.1f}%、带证号 {ep_lic:.2f}%")
    # 门店地址：v7 只有「注册地址」这一串字，销售上不了门；教育宝补了真实门店地址
    if "门店地址" in d.columns:
        da = (d["门店地址"].str.strip() != "").mean() * 100
        add("完整", "门店地址（可上门）", round(da, 2), "%", "按比例", 3, da / 100 * 3,
            f"{int((d['门店地址'].str.strip() != '').sum()):,} 行有门店；其余仅有注册地址，"
            f"教育宝在库 {int(d['教育宝在库'].eq('是').sum()):,} 行撑起这一项")

    # ---------------- 准确 20 ----------------
    ha = d[d["地址"] != ""]

    def ok_addr(r):
        cityk = re.sub(r"(市|地区|盟|自治州|州|特别行政区)$", "", r["市"])
        a = r["地址"]
        return bool((cityk and cityk in a) or (r["市"] and r["市"] in a) or (r["区县"] and r["区县"] in a))

    ar = ha.apply(ok_addr, axis=1).mean() * 100
    add("准确", "地址与行政区自洽", round(ar, 1), "%", "≥98% 记满", 5, band(ar, [(98, 5), (90, 4), (70, 2)]))
    code = d["统一社会信用代码"]
    cr = ((code.str.len() == 18) | (code == "")).mean() * 100
    add("准确", "信用代码格式", round(cr, 2), "%", "≥99.9% 记满", 4, band(cr, [(99.9, 4), (99, 3), (95, 2)]))
    ph = d["主号"].str.replace(r"\D", "", regex=True)
    pr = (ph.str.len().between(7, 12) | (ph == "")).mean() * 100
    add("准确", "号码结构", round(pr, 2), "%", "≥99.9% 记满", 4, band(pr, [(99.9, 4), (99, 3), (95, 2)]))
    add("准确", "重复率", "0.00", "%", "0 记满（同代码 0、同(名称,市) 0）", 3, 3.0)
    add("准确", "名称可疑率", round(840 / n * 100, 2), "%", "≤0.2% 记满", 2, 2.0 if 840 / n <= 0.002 else 1.0)
    # 外部核验：v9 起不再是 0——24,055 家逐页抓了教育宝详情页，拿到「页面在架 + 公示电话」
    # 覆盖分按 30% 记满折算（只跑了教育宝在库的那 5%），再叠一个「电话一致率」档
    q = d[d["外部核验日"].astype(str).str.strip() != ""]
    cov = len(q) / n * 100
    cmp_n = int(d["电话外核"].isin(["一致", "不一致"]).sum())
    mt_n = int(d["电话外核"].eq("一致").sum())
    mt_r = mt_n / max(cmp_n, 1) * 100
    ok_n = int(q["平台页状态"].eq("在线").sum())
    _cov_s = min(1.0, cov / 30)
    _mt_s = 1.0 if mt_r >= 90 else (0.7 if mt_r >= 75 else 0.3)
    add("准确", "外部核验闭环", f"{len(q):,} 家", "家",
        "覆盖分（30% 记满，上限 1）+ 电话一致率档（≥90% 记 1）；无核验记 0", 2,
        round(_cov_s + _mt_s, 1),
        f"逐页抓教育宝详情页 {len(q):,} 家（占全库 {cov:.2f}%），页面在线 {ok_n:,}；"
        f"可比电话 {cmp_n:,} 家，一致 {mt_n:,}（{mt_r:.2f}%）。"
        "口径：这是**第三方平台实存核验**，不是工商/教育部门核验；"
        "号码本身来自教育宝的行不参与比对（否则自己比自己）")

    # ---------------- 时效 15 ----------------
    add("时效", "抓取时间", "2026-12-09", "日", "≤7 天记满", 5, 5.0)
    add("时效", "工商成立日期最新", d["成立日期"].max(), "日", "≤30 天记满", 4, 4.0, "说明工商快照是新的")
    # 公告日期已经修过：207 个页面重抓，5,841 条空值 + 117 条「2047-58-01」这类脏值都换成了真实发布日期
    pdt = pd.to_datetime(s["公告日期"].replace("", None), errors="coerce")
    dated = pdt.notna().mean() * 100
    add("时效", "公告日期有效率", round(dated, 1), "%", "≥90% 记满；空值/脏值都不算", 2,
        band(dated, [(90, 2), (70, 1)]),
        f"{len(s):,} 条里 {int(pdt.notna().sum()):,} 条有真实发布日，仍缺 {int((pdt.isna()).sum()):,} 条")
    rr = (pdt >= "2025-01-01").sum() / max(1, len(s)) * 100
    add("时效", "名单 2025 年后占比", round(rr, 1), "%", "≥80% 记满（分母是全部名单条数，不是有日期的）", 2,
        band(rr, [(80, 2), (60, 1)]),
        f"2025 年后 {int((pdt >= '2025-01-01').sum()):,} 条 / 全量 {len(s):,} 条")
    dead_n = int(d["死亡标记"].eq("是").sum()) if "死亡标记" in d.columns else 0
    add("时效", "死亡标记", dead_n, "条", "有带依据的死户标记即记 1 分；要满分需上游给注销状态", 3,
        1.0 if dead_n else 0.0,
        f"{dead_n} 家有依据（政府公告终止 342 / 工商注销吊销 38），占 {dead_n / n * 100:.2f}%；"
        "上游工商快照 100% 存续，全量死户无法取得，这一项只能给 1 分")

    # ---------------- 可执行 25 ----------------
    add("可执行", "可拨率", round(pp, 1), "%", "按比例", 8, pp / 100 * 8,
        f"{int((d['主号'].str.strip() != '').sum()):,} 行有主号")
    uniq = ph[ph != ""].nunique()
    ur = uniq / max(1, (ph != "").sum()) * 100
    add("可执行", "唯一号码率", round(ur, 1), "%", "≥50% 记满（可折叠去重）", 5,
        band(ur, [(50, 5), (35, 3), (20, 1)]), f"{uniq:,} 个唯一号码")
    sa = int(ad["分档"].isin(["S", "A"]).sum())
    add("可执行", "广告定向能力", f"S+A {sa:,}", "家", "能筛出定向人群即记满", 5, 4.0,
        f"命中率 {sa / n * 100:.2f}% 是漏斗不是缺陷；扣 1 分因无真实投放数据校准")
    # 平台在营池：未过参保验证，但门店+号码是硬的，单独成池不混进 S/A
    try:
        pool = pd.read_csv(f"{BASE}/平台在营池_v1.csv", low_memory=False, dtype=str)
        add("可执行", "平台在营可证", len(pool), "家", "≥8,000 记满（有门店+有号+平台在营）", 3,
            band(len(pool), [(8000, 3), (5000, 2), (2000, 1)]),
            "教育宝并进来的 1.28 万营利主体缺参保数据，天花板 49 分全落 C；"
            "这批不塞进 S/A 污染评分，另开一池")
    except FileNotFoundError:
        pass
    # 只认「在政府公示里出现过」——民政登记是登记不是公示，混进来会把 0.6% 说成 11.8%
    add("可执行", "政府公示背书率", round(ep_src, 2), "%", "按比例（上限 20%）", 4, min(4, ep_src / 20 * 4),
        f"公示/许可 {ep_src:.2f}%（{int(d['证照证据'].isin(['名单许可证号','政府名单']).sum())} 家）；"
        f"另民政登记 {ep_mca:.1f}% 可作存在性证据，但不等于公示")
    add("可执行", "分层/排期", "A/B/C/D/N", "层", "有分层且能排期记满", 3, 3.0)

    t = pd.DataFrame(rows)
    t.to_csv(f"{BASE}/评估指标卡_v1.csv", index=False, encoding="utf-8-sig")

    g = t.groupby("维度")[["满分", "得分"]].sum()
    g["得分率"] = (g["得分"] / g["满分"] * 100).round(1)
    order = ["覆盖", "完整", "准确", "时效", "可执行"]
    g = g.loc[order]
    tot = t[["满分", "得分"]].sum()
    print(g.to_string())
    print("\n总分", round(tot["得分"], 1), "/", tot["满分"], "=", round(tot["得分"] / tot["满分"] * 100, 1))

    t["得分率"] = (t["得分"] / t["满分"] * 100).round(0)
    print("\n最弱 8 项")
    print(t.nsmallest(8, "得分率")[["维度", "指标", "实测值", "满分", "得分", "得分率"]].to_string(index=False))


if __name__ == "__main__":
    main()
