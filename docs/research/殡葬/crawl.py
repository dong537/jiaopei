# -*- coding: utf-8 -*-
"""殡葬领域信源扩展采集器。

约束：
- 仅普通 HTTP GET/POST，不登录、不绕过验证码；
- 单站最多 50 页 / 2000 条；
- 请求间隔 0.8-1.2s，超时 20s，失败重试 2 次；
- 原始 HTML 存 raw/，结构化结果存 data/。
"""
import csv, json, os, re, sys, time, random
import requests
from bs4 import BeautifulSoup
import urllib3
urllib3.disable_warnings()

BASE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(BASE, "raw"); DATA = os.path.join(BASE, "data")
os.makedirs(RAW, exist_ok=True); os.makedirs(DATA, exist_ok=True)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
HEAD = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
S = requests.Session(); S.headers.update(HEAD)

MAX_PAGES, MAX_RECORDS = 50, 2000
FIELDS = ["source_id", "source_name", "source_type", "record_type", "name", "org_type",
          "province", "city", "district", "address", "phone", "price", "price_unit",
          "service", "contact_extra", "source_url", "fetched_at", "note"]

STATS = []


def fetch(url, method="GET", data=None, timeout=20, retries=2, referer=None):
    h = dict(HEAD)
    if referer:
        h["Referer"] = referer
    last = None
    for i in range(retries + 1):
        try:
            if method == "POST":
                r = S.post(url, data=data, headers=h, timeout=timeout, verify=False)
            else:
                r = S.get(url, headers=h, timeout=timeout, verify=False)
            r.encoding = r.apparent_encoding or "utf-8"
            if r.status_code in (403, 429) and i < retries:
                time.sleep(3 + i * 2); continue
            return r
        except Exception as e:
            last = e
            time.sleep(1.5 + i)
    raise last


def sleep():
    time.sleep(0.8 + random.random() * 0.6)


def rec(sid, sname, stype, rtype, **kw):
    d = {k: "" for k in FIELDS}
    d.update(source_id=sid, source_name=sname, source_type=stype, record_type=rtype,
             fetched_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    d.update({k: (v if v is not None else "") for k, v in kw.items()})
    return d


def save(sid, rows, pages, note=""):
    p = os.path.join(DATA, f"{sid}.csv")
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS); w.writeheader(); w.writerows(rows)
    st = {"source_id": sid, "records": len(rows), "pages": pages, "note": note,
          "file": os.path.relpath(p, BASE).replace("\\", "/")}
    STATS.append(st)
    print(f"[OK] {sid}: {len(rows)} 条 / {pages} 页 {note}")


def tables(soup):
    return [t for t in soup.find_all("table")]


def grid(tb):
    out = []
    for tr in tb.find_all("tr"):
        out.append([c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])])
    return out


# ---------------- 1. 中国殡葬网（民政部官方 API） ----------------
def crawl_zgbznet():
    sid, name, typ = "zgbznet", "中国殡葬网（民政部）", "官方机构平台"
    rows = []
    api = "https://www.zgbznet.com.cn/zgbzw.publicitylistjson.phtml?sidx=city&sord=asc&rows=50&page={}"
    total = None
    pages = 0
    for page in range(1, MAX_PAGES + 1):
        r = fetch(api.format(page), method="POST", referer="https://www.zgbznet.com.cn/fwdt.dhtml")
        pages += 1
        try:
            js = json.loads(r.text)
        except Exception:
            break
        total = js.get("records", total)
        batch = js.get("rows") or []
        if not batch:
            break
        for it in batch:
            rows.append(rec(sid, name, typ, "机构",
                            name=it.get("department_name", ""),
                            org_type=it.get("department_type", ""),
                            province=it.get("province_name", ""),
                            city=it.get("city_name", ""),
                            address=it.get("address", ""),
                            phone=it.get("phone", ""),
                            service=it.get("bury_serve", ""),
                            contact_extra=it.get("lng_lat", ""),
                            source_url="https://www.zgbznet.com.cn/gsxq.dhtml?id=" + str(it.get("id", "")),
                            note="官方公示点"))
        if len(rows) >= MAX_RECORDS:
            break
        sleep()
    rows = rows[:MAX_RECORDS]
    save(sid, rows, pages, f"接口总记录 {total}，按单站上限截取 {len(rows)}")


# ---------------- 2-10. 官方表格页 ----------------
def crawl_table(sid, name, typ, url, header_row, cols, rtype="机构", default=None,
                extra_note="", table_index=0, pad_to=0):
    """cols: dict 字段->列索引；header_row: 表头所在行索引"""
    r = fetch(url)
    open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser")
    tbs = tables(s)
    if len(tbs) <= table_index:
        save(sid, [], 1, "未找到表格"); return
    g = grid(tbs[table_index])
    rows = []
    default = default or {}
    for line in g[header_row + 1:]:
        if not line or len(line) < 2:
            continue
        cells = [c.strip() for c in line]
        if all(not c for c in cells):
            continue
        # 合并单元格导致列数不足时右对齐补齐（地区列被 rowspan 合并）
        need = max(max(cols.values()) + 1, pad_to)
        if len(cells) < need:
            cells = [""] * (need - len(cells)) + cells
        kw = {}
        for k, i in cols.items():
            v = cells[i] if i < len(cells) else ""
            if k in ("district", "city", "province") and v.strip().isdigit():
                v = ""      # 序号误入行政区列
            kw[k] = v
        if not kw.get("name"):
            continue
        kw.update(default)
        rows.append(rec(sid, name, typ, rtype, source_url=url,
                        note=extra_note, **kw))
    save(sid, rows, 1, extra_note)


def crawl_ah():
    sid, name, typ = "ah_mzt", "安徽省民政厅·全省殡葬服务机构名录", "官方名录"
    url = "https://mz.ah.gov.cn/ztzl/bzgg/bzfwjgmlbyggyxgmjyxgm/120305311.html"
    r = fetch(url); open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser"); g = grid(tables(s)[0])
    rows = []; city = ""; sub = ""
    for line in g[1:]:
        cells = [c.strip() for c in line]
        if len(cells) >= 4:
            city, a, b, c = cells[0], cells[1], cells[2], cells[3]
        elif len(cells) == 3:
            a, b, c = cells[0], cells[1], cells[2]
        else:
            continue
        if a:
            rows.append(rec(sid, name, typ, "机构", name=a, org_type="殡仪馆",
                            province="安徽省", city=city, source_url=url, note="名录表格"))
        if b:
            rows.append(rec(sid, name, typ, "机构", name=b, org_type="公益性公墓",
                            province="安徽省", city=city, source_url=url, note="名录表格"))
        if c:
            rows.append(rec(sid, name, typ, "机构", name=c, org_type="经营性公墓",
                            province="安徽省", city=city, source_url=url, note="名录表格"))
    save(sid, rows, 1, "一张表三列拆分为三类机构")


def crawl_jinan():
    sid, name, typ = "jinan_mzj", "济南市民政局·全市殡仪服务机构", "官方名录"
    url = "https://jnmz.jinan.gov.cn/col127046/art/2025/art_127046_4789278.html"
    r = fetch(url); open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser"); tbs = tables(s)
    rows = []
    if len(tbs) > 1:
        for line in grid(tbs[1])[1:]:
            if len(line) >= 3 and line[0]:
                rows.append(rec(sid, name, typ, "机构", name=line[0], org_type="殡仪馆",
                                address=line[1], phone=line[2], city="济南市", source_url=url))
    if len(tbs) > 2:
        for line in grid(tbs[2])[1:]:
            if len(line) >= 3 and line[0]:
                rows.append(rec(sid, name, typ, "机构", name=line[0], org_type="经营性公墓",
                                address=line[1], phone=line[2], city="济南市", source_url=url))
    save(sid, rows, 1, "两张表：殡仪馆 + 经营性公墓")


def crawl_bj():
    sid, name, typ = "bj_mzj", "北京市民政局·殡葬收费项目公示", "官方价格公示"
    url = "https://mzj.beijing.gov.cn/art/2026/8/19/art_371_692998.html"
    r = fetch(url); open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser")
    rows = []
    for a in s.find_all("a", href=True):
        if ".pdf" in a["href"].lower():
            href = a["href"]
            full = href if href.startswith("http") else "https://mzj.beijing.gov.cn" + href
            title = a.get_text(" ", strip=True) or full.split("/")[-1]
            rows.append(rec(sid, name, typ, "价格文件", name=title, org_type="价目表",
                            source_url=full, note="PDF 价目表直链"))
    save(sid, rows, 1, "官方公示附件 PDF 直链")


def crawl_text_list(sid, name, typ, url, pattern, rtype="机构", note=""):
    r = fetch(url); open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser")
    for t in s(["script", "style"]):
        t.decompose()
    txt = re.sub(r"\s+", " ", s.get_text(" "))
    items = re.findall(pattern, txt)
    BAD = ("拟支持", "支持", "建设", "通过", "应当", "提供", "自愿", "到达", "家属",
           "丧属", "遗体", "正规", "民政部门", "项目", "名单", "公示", "可选择",
           "部分", "城市地区", "经营性公墓", "公益性公墓")
    rows, seen = [], set()
    for it in items:
        nm = it.strip(" 、，。；：")
        if not (2 < len(nm) < 40):
            continue
        if any(b in nm for b in BAD):
            continue
        if nm in seen:
            continue
        seen.add(nm)
        rows.append(rec(sid, name, typ, rtype, name=nm, source_url=url, note=note))
    save(sid, rows, 1, note)


# ---------------- 商业站 ----------------
def crawl_suzhou():
    sid, name, typ = "suzhou_mzj", "苏州市民政局·殡仪服务点与经营性公墓", "官方名录"
    url = "https://minzhengju.suzhou.gov.cn/mzj/byggm/nav_tt.shtml"
    r = fetch(url); open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser"); tbs = tables(s)
    rows = []
    if len(tbs) > 0:
        for line in grid(tbs[0])[1:]:
            if len(line) >= 4 and line[1]:
                rows.append(rec(sid, name, typ, "机构", name=line[1], org_type="殡仪馆",
                                address=line[2], phone=line[3], city="苏州市", source_url=url))
    if len(tbs) > 1:
        for line in grid(tbs[1])[1:]:
            if len(line) == 4:
                line = [""] + line   # 区域列被 rowspan 合并
            if len(line) >= 5 and line[2]:
                dist = line[1] if not line[1].strip().isdigit() else ""
                rows.append(rec(sid, name, typ, "机构", name=line[2], org_type="经营性公墓",
                                district=dist, address=line[3], phone=line[4],
                                city="苏州市", source_url=url))
    save(sid, rows, 1, "两张表：殡仪馆 + 经营性公墓")



def crawl_fee(sid, name, typ, url, default, note=""):
    """收费清单表：合并单元格多，按“项目名 + 首个数字 + 首个含元/单位单元格”抽取。"""
    r = fetch(url)
    open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser")
    g = grid(tables(s)[0])
    rows = []
    for line in g[2:]:
        cells = [c.strip() for c in line]
        if len(cells) < 3:
            continue
        nm = cells[1] if len(cells) > 1 else ""
        if not nm or nm.isdigit() or re.fullmatch(r"[\d\.\s]+", nm):
            continue
        price, unit = "", ""
        for c in cells[2:]:
            if not price and re.fullmatch(r"\d+(\.\d+)?", c):
                price = c
                continue
            if price and not unit and re.search(r"(元|具|次|天|月|盒|公里|平方米)", c) and not re.fullmatch(r"\d+(\.\d+)?", c):
                unit = c
                break
        if not price:
            continue        # 说明性行，无价格
        rows.append(rec(sid, name, typ, "价格", name=nm, price=price, price_unit=unit,
                        source_url=url, note=note, **default))
    save(sid, rows, 1, note)


def crawl_b2b168():
    sid, name, typ = "b2b168", "八方资源网·殡葬企业黄页", "B2B黄页"
    rows = []; pages = 0
    for p in range(1, MAX_PAGES + 1):
        url = "https://www.b2b168.com/k-binzang/" if p == 1 else f"https://www.b2b168.com/k-binzang/l-{p}.html"
        try:
            r = fetch(url)
        except Exception:
            break
        pages += 1
        s = BeautifulSoup(r.text, "html.parser")
        items = s.select("li.company-list-item")
        if not items:
            items = s.select("li.list-item")
        got = 0
        for li in items:
            a = li.select_one("a.list-item-title-text") or li.find("a", href=True)
            if not a:
                continue
            nm = (a.get("title") or a.get_text(" ", strip=True)).strip()[:80]
            loc = li.select_one("div.szdL")
            area = ""
            if loc:
                area = re.sub(r"^\s*所在地\s*[:：]?\s*", "", loc.get_text(" ", strip=True)).strip()
            prod = li.select_one("div.detail-float-items")
            svc = ""
            if prod:
                svc = re.sub(r"^\s*主营产品\s*[:：]?\s*", "", prod.get_text(" ", strip=True)).strip()[:200]
            emp = li.select_one("div.szdR")
            empn = ""
            if emp:
                empn = re.sub(r"^\s*员工人数\s*[:：]?\s*", "", emp.get_text(" ", strip=True)).strip()
            desc = li.select_one("p.gs_n")
            note = "黄页列表"
            if desc:
                note = re.sub(r"\s+", " ", desc.get_text(" ", strip=True))[:120]
            rows.append(rec(sid, name, typ, "企业", name=nm, address=area,
                            service=svc, contact_extra=empn,
                            source_url="https:" + a.get("href", "") if a.get("href", "").startswith("//") else a.get("href", ""),
                            note=note))
            got += 1
        if got == 0:
            break
        if len(rows) >= MAX_RECORDS:
            break
        sleep()
    rows = rows[:MAX_RECORDS]
    save(sid, rows, pages, "站方标称 2881 条，列表分页实际仅开放到第 13 页")


def crawl_jnmudi():
    sid, name, typ = "jnmudi", "济南墓地网·陵园名录", "区域陵园平台"
    url = "https://www.jnmudi.com/admins.php/lingyuan/index.html"
    r = fetch(url); open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser")
    rows = []
    for a in s.find_all("a", href=True):
        if "lingyuan/view/id" in a["href"]:
            txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            m = re.search(r"^(.*?)\s*￥?\s*([\d\.]+万起)", txt)
            nm = m.group(1) if m else txt[:20]
            price = m.group(2) if m else ""
            rest = txt[m.end():] if m else txt
            # 去掉营销标签，只保留地址段
            rest = re.split(r"\s+(?:性价比高|三面环山|藏风聚气|人文景观|星级服务|高端陵园|花园式|"
                            r"山环水抱|交通便利|风景优美|佛光普照|免费专车|购墓优惠|精美礼品)", rest)[0]
            rows.append(rec(sid, name, typ, "机构", name=nm, org_type="陵园/公墓",
                            city="济南市", address=rest.strip()[:60], price=price,
                            source_url="https://www.jnmudi.com" + a["href"], note="列表价"))
    # 去重（同 id 多次出现）
    seen, uniq = set(), []
    for x in rows:
        if x["source_url"] in seen:
            continue
        seen.add(x["source_url"]); uniq.append(x)
    save(sid, uniq, 1, "列表页 22 家陵园含起价")


def crawl_ixuanmu():
    sid, name, typ = "ixuanmu", "万古千秋选墓网·殡葬企业与墓园", "公墓陵园平台"
    rows = []; pages = 0
    for path, rtype in [("/corp.shtml", "企业"), ("/cemetery.shtml", "机构")]:
        url = "https://www.ixuanmu.com" + path
        try:
            r = fetch(url)
        except Exception:
            continue
        pages += 1
        s = BeautifulSoup(r.text, "html.parser")
        for a in s.find_all("a", href=True):
            h = a["href"]
            if re.search(r"/(my|gm)\d+\.shtml", h):
                t = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
                if len(t) < 2:
                    continue
                if len(t) > 18:
                    t = t.split(" ")[0]
                rows.append(rec(sid, name, typ, rtype, name=t[:40],
                                source_url=h if h.startswith("http") else "https://www.ixuanmu.com" + h,
                                note="列表"))
        sleep()
    seen, uniq = set(), []
    for x in rows:
        k = (x["name"], x["source_url"])
        if k in seen: continue
        seen.add(k); uniq.append(x)
    save(sid, uniq[:MAX_RECORDS], pages, "企业页 + 墓园页")


def crawl_yzgmw():
    sid, name, typ = "yzgmw", "殡仪用品网·服务机构", "区域殡葬平台"
    url = "https://www.yzgmw.com/products"
    r = fetch(url); open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser")
    rows = []
    for a in s.find_all("a", href=True):
        t = a.get_text(" ", strip=True)
        if re.search(r"(陵园|公墓|墓园|安乐堂|生命园|纪念园)$", t) and 2 < len(t) < 30:
            rows.append(rec(sid, name, typ, "机构", name=t, org_type="陵园/公墓",
                            city="重庆市", source_url=url, note="站内服务机构栏"))
    seen, uniq = set(), []
    for x in rows:
        if x["name"] in seen: continue
        seen.add(x["name"]); uniq.append(x)
    save(sid, uniq, 1, "重庆区域站点，条目较少")


def crawl_baidu_b2b():
    sid, name, typ = "baidu_b2b", "百度B2B·祭祀殡葬用品厂家榜", "B2B榜单"
    url = "https://b2bdata.baidu.com/rank/all-area/general-supplies/sacrificial-funeral-supplies"
    r = fetch(url); open(os.path.join(RAW, sid + ".html"), "w", encoding="utf-8").write(r.text)
    s = BeautifulSoup(r.text, "html.parser")
    rows = []
    for tb in tables(s):
        for line in grid(tb):
            if len(line) >= 4 and re.search(r"(公司|厂|店|部)$", line[0].strip()):
                rows.append(rec(sid, name, typ, "企业", name=line[0].strip(),
                                price=line[2] if len(line) > 2 else "",
                                address=line[1] if len(line) > 1 else "",
                                source_url=url, note="榜单表"))
    save(sid, rows, 1, "榜单仅 10 家，样本小")


def crawl_zangli():
    sid, name, typ = "zangli", "安礼通·殡葬政策与殡仪馆资讯", "殡葬信息平台"
    rows = []; pages = 0
    for cat, cname in [("7", "殡葬政策"), ("5", "殡仪馆"), ("8", "殡葬招投标")]:
        url = f"https://www.zangli.com/category-{cat}.html"
        try:
            r = fetch(url)
        except Exception:
            continue
        pages += 1
        s = BeautifulSoup(r.text, "html.parser")
        for a in s.find_all("a", href=True):
            if "/post/" in a["href"]:
                t = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
                if len(t) < 6:
                    continue
                rows.append(rec(sid, name, typ, "资讯", name=t[:80], org_type=cname,
                                source_url="https://www.zangli.com" + a["href"], note="文章列表"))
        sleep()
    seen, uniq = set(), []
    for x in rows:
        if x["source_url"] in seen: continue
        seen.add(x["source_url"]); uniq.append(x)
    save(sid, uniq[:MAX_RECORDS], pages, "政策/殡仪馆/招投标栏目文章")


def main():
    tasks = []
    tasks.append(("zgbznet", crawl_zgbznet))
    tasks.append(("gd_mzt", lambda: crawl_table(
        "gd_mzt", "广东省民政厅·经营性公墓基本信息", "官方名录",
        "https://smzt.gd.gov.cn/zwgk/zdly/bygxxgkb/content/post_4983686.html",
        1, {"name": 2, "city": 1, "address": 3}, default={"org_type": "经营性公墓", "province": "广东省"},
        extra_note="官方表格 108 行")))
    tasks.append(("hlj_mzt", lambda: crawl_table(
        "hlj_mzt", "黑龙江省民政厅·殡葬服务机构基本信息", "官方名录",
        "https://mzt.hlj.gov.cn/mzt/c103774/202605/c00_31941968.shtml",
        1, {"name": 3, "phone": 4, "address": 5, "city": 1, "district": 2},
        default={"org_type": "经营性公墓", "province": "黑龙江省"}, extra_note="官方表格")))
    tasks.append(("zj_mzt", lambda: crawl_table(
        "zj_mzt", "浙江省民政厅·全省殡仪馆一览表", "官方名录",
        "https://mzt.zj.gov.cn/art/2023/9/6/art_1632782_58933932.html",
        0, {"city": 0, "name": 1, "phone": 2, "address": 3},
        default={"org_type": "殡仪馆", "province": "浙江省"}, extra_note="官方表格",
        table_index=1)))
    tasks.append(("ah_mzt", crawl_ah))
    tasks.append(("fj_mzt", lambda: crawl_table(
        "fj_mzt", "福建省民政厅·经营性公墓和骨灰楼堂基本情况表", "官方名录",
        "https://mzt.fujian.gov.cn/yw/mzdt/201912/t20191213_5151684.htm",
        0, {"name": 1, "contact_extra": 2, "address": 3},
        default={"org_type": "经营性公墓", "province": "福建省"}, extra_note="2019 年表格")))
    tasks.append(("jinan_mzj", crawl_jinan))
    tasks.append(("gl_mzj", lambda: crawl_table(
        "gl_mzj", "桂林市民政局·殡葬服务机构登记备案公示", "官方名录",
        "https://mzj.guilin.gov.cn/tzgg/t27579304.shtml",
        0, {"name": 0, "org_type": 1, "address": 2, "phone": 3, "contact_extra": 4},
        default={"province": "广西壮族自治区", "city": "桂林市"}, extra_note="官方备案表")))
    tasks.append(("yn_mzt", lambda: crawl_table(
        "yn_mzt", "云南省民政厅·经营性公墓联系方式及地址", "官方名录",
        "https://ynmz.yn.gov.cn/zwgk/fdzdgknr/shsw/202312/t20231211_3819055.html",
        1, {"name": 1, "address": 2, "phone": 3},
        default={"org_type": "经营性公墓", "province": "云南省"}, extra_note="官方表格")))
    tasks.append(("hukou", lambda: crawl_fee(
        "hukou", "湖口县·殡葬服务机构收费集中公示", "官方价格公示",
        "https://www.hukou.gov.cn/mzj/tzgg/202609/t20260928_7336293.html",
        {"province": "江西省", "city": "九江市", "district": "湖口县",
         "org_type": "殡仪馆收费项目"}, note="县级收费清单")))
    tasks.append(("fogang", lambda: crawl_fee(
        "fogang", "佛冈县·殡葬服务机构收费集中公示", "官方价格公示",
        "https://www.fogang.gov.cn/ywdt/gggs/tzgg/content/post_2213519.html",
        {"province": "广东省", "city": "清远市", "district": "佛冈县",
         "org_type": "殡仪馆收费项目"}, note="县级收费清单")))
    tasks.append(("bj_mzj", crawl_bj))
    tasks.append(("hn_mzt", lambda: crawl_text_list(
        "hn_mzt", "湖南省民政厅·殡葬领域项目公示", "官方公示",
        "https://mzt.hunan.gov.cn/xxgk/tzgg/202606/t20260618_34007482.html",
        r"[\u4e00-\u9fa5]{2,15}(?:殡仪馆|公墓|骨灰堂|墓地)", note="公示正文机构名")))
    tasks.append(("gz_mzt", lambda: crawl_text_list(
        "gz_mzt", "贵州省民政厅·遵义殡葬服务机构电话", "官方名录",
        "https://mzt.guizhou.gov.cn/xwzx/sxxx/202611/t20261109_91085417.html",
        r"[\u4e00-\u9fa5]{2,20}(?:殡仪馆|火化场|殡仪服务站|公墓|陵园)", note="正文机构名")))
    tasks.append(("sc_mzt", lambda: crawl_text_list(
        "sc_mzt", "四川省民政厅·各市州殡葬服务机构名单（索引）", "官方索引",
        "https://mzt.sc.gov.cn/scmzt/gsgg/2026/7/3/9f9593c336bc4093977aa7833dc3ce6f.shtml",
        r"[\u4e00-\u9fa5]{2,8}市", rtype="索引", note="各市州公示链接索引")))
    tasks.append(("b2b168", crawl_b2b168))
    tasks.append(("suzhou_mzj", crawl_suzhou))
    tasks.append(("liaocheng_mzj", lambda: crawl_table(
        "liaocheng_mzj", "聊城市民政局·殡仪馆基本信息", "官方名录",
        "http://smzj.liaocheng.gov.cn/channel_6809f7cb261ee442241df4c9/doc_682be7284dc6b7878affad34.html",
        1, {"name": 1, "address": 2, "phone": 3},
        default={"org_type": "殡仪馆", "province": "山东省", "city": "聊城市"},
        extra_note="季度更新表")))
    tasks.append(("zjg_mzj", lambda: crawl_table(
        "zjg_mzj", "张家港市民政局·殡葬服务机构名录", "官方名录",
        "https://www.zjg.gov.cn/zjgszwz/fgw01kpcpuegmqtmtdktkg/202507/69e6a6613e004e73a98e235fe540ee9a.shtml",
        0, {"district": 1, "name": 2, "org_type": 3, "contact_extra": 4},
        default={"province": "江苏省", "city": "苏州市"}, extra_note="县级名录 39 条",
        pad_to=6)))
    tasks.append(("jnmudi", crawl_jnmudi))
    tasks.append(("ixuanmu", crawl_ixuanmu))
    tasks.append(("yzgmw", crawl_yzgmw))
    tasks.append(("baidu_b2b", crawl_baidu_b2b))
    tasks.append(("zangli", crawl_zangli))

    only = sys.argv[1:] if len(sys.argv) > 1 else None
    for sid, fn in tasks:
        if only and sid not in only:
            continue
        t0 = time.time()
        try:
            fn()
        except Exception as e:
            print(f"[FAIL] {sid}: {type(e).__name__}: {str(e)[:150]}")
            STATS.append({"source_id": sid, "records": 0, "pages": 0,
                          "note": "失败：" + type(e).__name__ + " " + str(e)[:120], "file": ""})
        print(f"     {sid} 用时 {time.time()-t0:.1f}s")

    json.dump(STATS, open(os.path.join(BASE, "crawl_stats.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
