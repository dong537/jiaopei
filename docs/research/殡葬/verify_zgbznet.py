# -*- coding: utf-8 -*-
"""
殡葬名单状态核验：重抓中国殡葬网（民政部一零一研究所主办）详情页
判据：页面仍能打开且正文出现该机构名称 → 在册；否则 → 疑似下架/撤并
同时比对电话、地址是否与名录一致
"""
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import requests

requests.packages.urllib3.disable_warnings()

BASE = "https://www.zgbznet.com.cn/gsxq.dhtml?id="
SRC = "deliverables/殡葬_事业单位与公益性设施名单.csv"
OUT_JSONL = "_verify/verify.jsonl"
OUT_CSV = "deliverables/殡葬_名单状态核验_全量.csv"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}

TAG = re.compile(r"<script.*?</script>|<style.*?</style>", re.S)
TAG2 = re.compile(r"<[^>]+>")
WS = re.compile(r"[\s\u3000]+")
NORM = re.compile(r"[\s\u3000（）()·、,，\-—_]")


def norm(s):
    return NORM.sub("", str(s or ""))


def fetch(row_id, name):
    url = BASE + row_id
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=25, verify=False)
            r.encoding = r.apparent_encoding
            html = r.text
            txt = WS.sub("", TAG2.sub(" ", TAG.sub("", html)))
            live = norm(name) in norm(txt) and "中国殡葬网" in txt
            # 平台模板报错：serve_image 为 null = 记录在但缺图；zgbzwRegister 为 null = 记录缺失
            if not live and "templateerror" in norm(txt).lower():
                if "serve_image" in txt:
                    live = 1
            elif not live and "templateerror" in norm(txt).lower():
                pass
            # 抓页面上的电话段（"联系我们"到"版权所有"之间）
            phone = ""
            m = re.search(r"联系我们(.{0,200}?)版权所有", txt)
            if m:
                phone = m.group(1).strip()
            return {"id": row_id, "name": name, "live": int(live), "len": len(html),
                    "page_phone": phone[:120], "err": ""}
        except Exception as e:
            if attempt == 2:
                return {"id": row_id, "name": name, "live": -1, "len": 0,
                        "page_phone": "", "err": str(e)[:120]}
            time.sleep(1.5 * (attempt + 1))


def main():
    os.makedirs("_verify", exist_ok=True)
    d = pd.read_csv(SRC, dtype=str, low_memory=False)
    z = d[d["来源ID"] == "zgbznet"].copy()
    ids = [(str(r["来源URL"]).split("id=")[-1], r["机构名称"]) for _, r in z.iterrows()]
    print(f"待核验 {len(ids)} 条", flush=True)

    done = set()
    if os.path.exists(OUT_JSONL):
        with open(OUT_JSONL, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["id"])
                except Exception:
                    pass
        print(f"断点已有 {len(done)}", flush=True)

    todo = [(i, n) for i, n in ids if i not in done]
    with open(OUT_JSONL, "a", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(fetch, i, n): i for i, n in todo}
        cnt = 0
        for fu in as_completed(futs):
            rec = fu.result()
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            cnt += 1
            if cnt % 300 == 0:
                print(f"  {cnt}/{len(todo)}", flush=True)

    # 汇总
    recs = []
    with open(OUT_JSONL, encoding="utf-8") as f:
        for line in f:
            try:
                recs.append(json.loads(line))
            except Exception:
                pass
    v = pd.DataFrame(recs).drop_duplicates("id")
    m = z.copy()
    m["_id"] = m["来源URL"].str.split("id=").str[-1]
    m = m.merge(v, left_on="_id", right_on="id", how="left", suffixes=("", "_v"))

    def lab(r):
        if r["live"] == 1:
            return "在册"
        if r["live"] == 0:
            return "疑似下架"
        return "抓取失败"

    m["状态核验"] = m.apply(lab, axis=1)
    m["页面电话"] = m["page_phone"].fillna("")

    MOBILE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
    LAND = re.compile(r"(?<!\d)(?:0\d{2,3}[-\s]?)?\d{7,8}(?!\d)")
    TEL400 = re.compile(r"(?<!\d)400[-\s]?\d{3}[-\s]?\d{4}(?!\d)")

    def tels(s):
        s = str(s or "")
        out = set(MOBILE.findall(s)) | set(x.replace("-", "").replace(" ", "") for x in TEL400.findall(s))
        for x in LAND.findall(s):
            d = re.sub(r"\D", "", x)
            out.add(d[-8:] if len(d) >= 8 else d)
        return {t for t in out if len(t) >= 7}

    def cmp_phone(a, b):
        A, B = tels(a), tels(b)
        if not B:
            return "页面无电话"
        if not A:
            return "名录无电话"
        return "一致" if A & B else "不一致"

    m["电话一致"] = [cmp_phone(a, b) for a, b in zip(m["电话"], m["页面电话"])]
    m["页面号码数"] = [len(tels(b)) for b in m["页面电话"]]
    print("\n=== 状态核验 ===")
    print(m["状态核验"].value_counts().to_string())
    print("\n=== 电话比对 ===")
    print(m["电话一致"].value_counts().to_string())
    m.drop(columns=["id", "len", "err", "_id"]).to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\n已写 {OUT_CSV}")


if __name__ == "__main__":
    main()
