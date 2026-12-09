# -*- coding: utf-8 -*-
"""
失效 URL 归位：把 404 的详情页在正确的城市子域上找回来
========================================================
现象：`mas.jiaoyubao.cn/edu/shyoubang/` → 404，但 `sh.jiaoyubao.cn/edu/shyoubang/` → 200。
原因不是机构下线，是**教育宝把机构挂到了邻近大城市的子域**（抽查规律：fz→xm 厦门、
qd→zb 淄博、gz→sz 深圳、dg→gz 广州、cq→cd 成都、chaozhou→fz/sz）。
依据：slug 本身就是城市的拼音码，`shyoubang` 的 `sh`、`xmjjs` 的 `xm` 都指得出城市。

做法：slug 前 2+ 位若能对上语料里出现过的子域名，就按「最长前缀优先」逐个回播，
命中（200 + 正文含「联系方式」）即改判在线，并把真正可打开的链接写进 `修正URL`。
slug 无城市前缀的，再用该机构「教育宝市」的常用子域兜一次。

用法： python jb_url_fix.py
产物： jb_页面核验_v1.tsv（原地更新，新增 `修正URL` 列）
"""
import os, re, time, random, threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import requests

BASE = r"C:\Users\Lenovo\WorkBuddy\2026-12-06-22-26-11\results\教培_信源扩充v2"
TSV = os.path.join(BASE, "jb_页面核验_v1.tsv")
V9 = os.path.join(BASE, "教培_全口径主体库_v9.csv")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
RE_UPD = re.compile(r'datetime="(\d{4}-\d{2}-\d{2})"')
RE_TEL = re.compile(r"联系电话\s*([0-9\-— ,，/]{7,60})")
RE_LOC = re.compile(r"位于([^，。；]{4,45})")

_lock = threading.Lock()
_stat = {"fixed": 0, "tried": 0, "dead": 0}


def host(u):
    m = re.match(r"https?://([^/]+)/", str(u))
    return m.group(1).split(".")[0] if m else ""


def slug(u):
    m = re.search(r"/edu/([^/]+)/?", str(u))
    return m.group(1) if m else ""


def text_of(html):
    b = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", html)
    t = re.sub(r"(?s)<[^>]+>", " ", b)
    return re.sub(r"\s+", " ", re.sub(r"&nbsp;|&#\d+;", " ", t)).strip()


def phones(txt):
    nums = []
    m = RE_TEL.search(txt)
    if m:
        for tok in re.split(r"[\s,，/]+", m.group(1)):
            x = re.sub(r"\D", "", tok)
            if 7 <= len(x) <= 12 and x not in nums:
                nums.append(x)
    return nums[:3]


def main():
    d = pd.read_csv(TSV, sep="\t", dtype=str).fillna("")
    if "修正URL" not in d.columns:
        d["修正URL"] = ""
    ok = d[d["状态"] == "在线"]
    subs = sorted({host(u) for u in ok["url"] if host(u)}, key=len, reverse=True)

    # 市 → 子域（取该市在语料里出现最多的那个）
    v = pd.read_csv(V9, dtype=str, low_memory=False, usecols=["教育宝cid", "教育宝市"]).fillna("")
    from collections import Counter
    c2s = {}
    cid_city = dict(zip([str(x).split(" / ")[0].strip() for x in v["教育宝cid"]], v["教育宝市"]))
    cnt = {}
    for cid, u in zip(d["cid"], d["url"]):
        ct = cid_city.get(str(cid).strip(), "")
        if ct:
            cnt.setdefault(ct, Counter())[host(u)] += 1
    for ct, cc in cnt.items():
        c2s[ct] = cc.most_common(1)[0][0]

    bad = d[d["状态"] == "失效"]
    print(f"失效 {len(bad)} 条；已知子域 {len(subs)} 个")

    local = threading.local()

    def run(idx):
        u = d.at[idx, "url"]
        sg = slug(u)
        cand = [x for x in subs if len(x) >= 2 and sg.startswith(x)]
        maybe = c2s.get(cid_city.get(str(d.at[idx, "cid"]).strip(), ""), "")
        if maybe and maybe not in cand:
            cand.append(maybe)
        if not hasattr(local, "s"):
            local.s = requests.Session()
        s = local.s
        for c in cand[:6]:
            if c == host(u):
                continue
            url = f"https://{c}.jiaoyubao.cn/edu/{sg}/"
            with _lock:
                _stat["tried"] += 1
            time.sleep(random.uniform(0.2, 0.6))
            try:
                r = s.get(url, timeout=15, headers={"User-Agent": UA})
            except Exception:
                continue
            if r.status_code != 200 or len(r.text) < 8000:
                continue
            r.encoding = r.apparent_encoding or "utf-8"
            txt = text_of(r.text)
            if len(txt) < 300 or "联系方式" not in txt:
                continue
            upd = ""
            j = r.text.find("最后更新时间")
            if j > 0:
                m = RE_UPD.search(r.text, j, j + 600)
                if m:
                    upd = m.group(1)
            ml = RE_LOC.search(txt)
            with _lock:
                d.at[idx, "http"] = "200"
                d.at[idx, "状态"] = "在线"
                d.at[idx, "页面类型"] = "认领店铺" if upd else "收录页"
                d.at[idx, "最后更新"] = upd
                d.at[idx, "页面电话"] = "|".join(phones(txt))
                d.at[idx, "页面地址"] = ml.group(1).strip() if ml else ""
                d.at[idx, "异常"] = ""
                d.at[idx, "修正URL"] = url
                _stat["fixed"] += 1
            return

    with ThreadPoolExecutor(max_workers=8) as ex:
        list(as_completed([ex.submit(run, i) for i in bad.index]))

    print(f"回播请求 {_stat['tried']} 次，修回 {_stat['fixed']} 条")
    d.to_csv(TSV, sep="\t", index=False, encoding="utf-8")
    print("状态:", d["状态"].value_counts().to_dict())


if __name__ == "__main__":
    main()
