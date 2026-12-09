# -*- coding: utf-8 -*-
"""汇总：合并全量 CSV、计算字段覆盖、生成信源清单。"""
import csv, glob, json, os, re
from collections import Counter

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
FIELDS = ["source_id", "source_name", "source_type", "record_type", "name", "org_type",
          "province", "city", "district", "address", "phone", "price", "price_unit",
          "service", "contact_extra", "source_url", "fetched_at", "note"]

META = {
 "zgbznet": ("中国殡葬网（民政部）", "https://www.zgbznet.com.cn/fwdt.dhtml", "官方机构平台",
             "机构名称/类型/省市区/地址/电话/安葬方式/经纬度/详情页", "全量 7857 条，按单站 2000 条上限截取"),
 "gd_mzt": ("广东省民政厅·经营性公墓基本信息", "https://smzt.gd.gov.cn/zwgk/zdly/bygxxgkb/content/post_4983686.html", "官方名录",
            "公墓名称/地市/地址", "官方表格 108 行"),
 "hlj_mzt": ("黑龙江省民政厅·殡葬服务机构基本信息", "https://mzt.hlj.gov.cn/mzt/c103774/202605/c00_31941968.shtml", "官方名录",
             "公墓名称/所属市/服务辖区/电话/地址", "官方表格"),
 "zj_mzt": ("浙江省民政厅·全省殡仪馆一览表", "https://mzt.zj.gov.cn/art/2023/9/6/art_1632782_58933932.html", "官方名录",
            "殡仪馆名称/地区/24 小时电话/地址", "2023 年发布"),
 "ah_mzt": ("安徽省民政厅·全省殡葬服务机构名录", "https://mz.ah.gov.cn/ztzl/bzgg/bzfwjgmlbyggyxgmjyxgm/120305311.html", "官方名录",
            "殡仪馆/公益性公墓/经营性公墓名称 + 地市", "单表三列拆分为三类机构"),
 "fj_mzt": ("福建省民政厅·经营性公墓和骨灰楼堂基本情况表", "https://mzt.fujian.gov.cn/yw/mzdt/201912/t20191213_5151684.htm", "官方名录",
            "项目名称/经营单位/所在地", "2019 年发布，时效较旧"),
 "jinan_mzj": ("济南市民政局·全市殡仪服务机构", "https://jnmz.jinan.gov.cn/col127046/art/2025/art_127046_4789278.html", "官方名录",
               "殡仪馆/经营性公墓名称/地址/电话", "两张表合并"),
 "suzhou_mzj": ("苏州市民政局·殡仪服务点与经营性公墓", "https://minzhengju.suzhou.gov.cn/mzj/byggm/nav_tt.shtml", "官方名录",
                "殡仪馆/公墓名称/区域/地址/电话", "两张表合并"),
 "gl_mzj": ("桂林市民政局·殡葬服务机构登记备案公示", "https://mzj.guilin.gov.cn/tzgg/t27579304.shtml", "官方名录",
            "机构名称/类别/地址/电话/备注", "含公益性公墓"),
 "yn_mzt": ("云南省民政厅·经营性公墓联系方式及地址", "https://ynmz.yn.gov.cn/zwgk/fdzdgknr/shsw/202312/t20231211_3819055.html", "官方名录",
            "公墓名称/地址/电话", "2023 年发布"),
 "liaocheng_mzj": ("聊城市民政局·殡仪馆基本信息", "http://smzj.liaocheng.gov.cn/channel_6809f7cb261ee442241df4c9/doc_682be7284dc6b7878affad34.html", "官方名录",
                   "殡仪馆名称/地址/电话", "季度更新"),
 "zjg_mzj": ("张家港市民政局·殡葬服务机构名录", "https://www.zjg.gov.cn/zjgszwz/fgw01kpcpuegmqtmtdktkg/202507/69e6a6613e004e73a98e235fe540ee9a.shtml", "官方名录",
             "机构名称/区镇/类别/性质/备注", "县级名录"),
 "bj_mzj": ("北京市民政局·殡葬收费项目公示", "https://mzj.beijing.gov.cn/art/2026/8/19/art_371_692998.html", "官方价格公示",
            "价目表名称/PDF 直链", "16 份 PDF，本次仅登记链接未下载正文"),
 "hukou": ("湖口县·殡葬服务机构收费集中公示", "https://www.hukou.gov.cn/mzj/tzgg/202609/t20260928_7336293.html", "官方价格公示",
           "服务项目/收费标准/计费单位/收费依据", "县级收费清单"),
 "fogang": ("佛冈县·殡葬服务机构收费集中公示", "https://www.fogang.gov.cn/ywdt/gggs/tzgg/content/post_2213519.html", "官方价格公示",
            "服务项目/收费标准/计费单位", "县级收费清单"),
 "hn_mzt": ("湖南省民政厅·殡葬领域项目公示", "https://mzt.hunan.gov.cn/xxgk/tzgg/202606/t20260618_34007482.html", "官方公示",
            "拟支持殡仪馆/公墓/骨灰堂名称", "正文抽取，非结构化表格"),
 "gz_mzt": ("贵州省民政厅·遵义殡葬服务机构电话", "https://mzt.guizhou.gov.cn/xwzx/sxxx/202611/t20261109_91085417.html", "官方名录",
            "殡仪馆/公墓名称", "正文抽取，电话未与名称配对"),
 "sc_mzt": ("四川省民政厅·各市州名单索引", "https://mzt.sc.gov.cn/scmzt/gsgg/2026/7/3/9f9593c336bc4093977aa7833dc3ce6f.shtml", "官方索引",
            "市州名称/下级公示链接", "索引页，未逐市展开"),
 "b2b168": ("八方资源网·殡葬企业黄页", "https://www.b2b168.com/k-binzang/", "B2B 黄页",
            "企业名称/所在地/主营产品/员工规模/详情页", "列表分页仅到第 13 页"),
 "jnmudi": ("济南墓地网·陵园名录", "https://www.jnmudi.com/admins.php/lingyuan/index.html", "区域陵园平台",
            "陵园名称/起价/地址", "22 家济南及周边陵园"),
 "ixuanmu": ("万古千秋选墓网·殡葬企业与墓园", "https://www.ixuanmu.com/corp.shtml", "公墓陵园平台",
             "企业/墓园名称/详情页", "企业页 + 墓园页"),
 "yzgmw": ("殡仪用品网·服务机构", "https://www.yzgmw.com/products", "区域殡葬平台",
           "重庆区域陵园/公墓名称", "条目少"),
 "baidu_b2b": ("百度 B2B·祭祀殡葬用品厂家榜", "https://b2bdata.baidu.com/rank/all-area/general-supplies/sacrificial-funeral-supplies", "B2B 榜单",
               "企业名称/地区/注册资本", "榜单仅 10 家"),
 "zangli": ("安礼通·殡葬政策与殡仪馆资讯", "https://www.zangli.com/category-7.html", "殡葬信息平台",
            "政策/殡仪馆/招投标文章标题与链接", "资讯类，非机构名录"),
}

FAILED = [
 ("gx_mzt", "广西民政厅·节地生态安葬公告", "https://mzt.gxzf.gov.cn/gg/t19671528.shtml", "HTTP 502（源站网关错误，重试仍失败）"),
 ("yn_bmfw", "云南省民政厅·殡葬便民服务", "https://ynmz.yn.gov.cn/bmfw", "跳转后仅返回 338 字节壳页，内容由 JS 渲染"),
 ("xjbt", "新疆兵团三师·殡仪基本服务收费标准", "https://xjbtnss.gov.cn/ztzl/zfgs/bm/mzj/mzjzhgs/202602/t20260205_64954.html", "HTTP 403 拒绝非浏览器请求"),
 ("cnbzfw", "中殡网·找厂家/找产品", "https://www.cnbzfw.com/company/?type=list", "企业与产品列表由 JS 异步渲染，静态 HTML 无条目；未逆向接口"),
 ("sq11467", "顺企网·殡葬用品加工黄页", "https://b2b.11467.com/search/-6ba1846c752854c1203b52a05de5.htm", "本机代理隧道对该域持续超时/502，无法稳定访问"),
 ("lingyuan024", "024 陵园网", "https://www.024lingyuan.com/", "首页返回 404（仅 9 字节）"),
 ("chinab2b", "中国供应商", "https://cn.china.cn/", "站内搜索页 404，未找到可用殡葬分类入口"),
]


STATS_PAGES = {"zgbznet": 40, "b2b168": 14, "ixuanmu": 2, "zangli": 3}


def main():
    STATS_PAGES.setdefault("__x", 0)
    allrows = []
    per = {}
    for f in sorted(glob.glob(os.path.join(DATA, "*.csv"))):
        sid = os.path.basename(f)[:-4]
        rows = [{k: (v.replace("\r", " ").replace("\n", " ") if isinstance(v, str) else v)
                 for k, v in r.items()}
                for r in csv.DictReader(open(f, encoding="utf-8-sig"))]
        per[sid] = rows
        allrows.extend(rows)

    with open(os.path.join(BASE, "殡葬_全量记录.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS); w.writeheader(); w.writerows(allrows)

    # 字段覆盖
    def cov(rows, k):
        return sum(1 for r in rows if str(r.get(k, "")).strip())

    # 清单
    out = []
    for sid, rows in per.items():
        nm, url, typ, fields, note = META.get(sid, (sid, "", "", "", ""))
        n = len(rows)
        out.append({
            "source_id": sid, "source_name": nm, "url": url, "source_type": typ,
            "status": "成功", "records": n, "pages": STATS_PAGES.get(sid, 1),
            "name_cov": f"{cov(rows,'name')}/{n}",
            "address_cov": f"{cov(rows,'address')}/{n}",
            "phone_cov": f"{cov(rows,'phone')}/{n}",
            "price_cov": f"{cov(rows,'price')}/{n}",
            "province_cov": f"{cov(rows,'province')}/{n}",
            "fields": fields, "note": note,
            "file": f"data/{sid}.csv",
        })
    for sid, nm, url, why in FAILED:
        out.append({"source_id": sid, "source_name": nm, "url": url, "source_type": "",
                    "status": "失败", "records": 0, "pages": "",
                    "name_cov": "", "address_cov": "", "phone_cov": "", "price_cov": "",
                    "province_cov": "", "fields": "", "note": why, "file": ""})

    cols = ["source_id", "source_name", "url", "source_type", "status", "records", "pages",
            "name_cov", "address_cov", "phone_cov", "price_cov", "province_cov",
            "fields", "note", "file"]
    with open(os.path.join(BASE, "信源清单.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); w.writerows(out)

    # 汇总
    total = len(allrows)
    ok = [o for o in out if o["status"] == "成功"]
    summary = {
        "生成时间": __import__("time").strftime("%Y-%m-%d %H:%M:%S"),
        "候选站点数": len(out),
        "成功站点数": len(ok),
        "失败站点数": len(out) - len(ok),
        "总记录数": total,
        "按类型": dict(Counter(r["record_type"] for r in allrows)),
        "按信源类型": dict(Counter(o["source_type"] for o in ok)),
        "字段覆盖": {
            "name": cov(allrows, "name"), "address": cov(allrows, "address"),
            "phone": cov(allrows, "phone"), "price": cov(allrows, "price"),
            "province": cov(allrows, "province"), "service": cov(allrows, "service"),
            "source_url": cov(allrows, "source_url"),
        },
        "字段覆盖率": {k: f"{v}/{total}（{v/total*100:.1f}%）" for k, v in {
            "name": cov(allrows, "name"), "address": cov(allrows, "address"),
            "phone": cov(allrows, "phone"), "price": cov(allrows, "price"),
            "province": cov(allrows, "province"), "service": cov(allrows, "service"),
            "source_url": cov(allrows, "source_url")}.items()},
    }
    json.dump(summary, open(os.path.join(BASE, "汇总统计.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))

    # 名称重复（跨站）提示
    nmc = Counter(r["name"].strip() for r in allrows if r["name"].strip())
    dups = [(k, v) for k, v in nmc.most_common(20) if v > 1]
    print("\n跨站同名 Top:", dups[:10])


if __name__ == "__main__":
    main()
