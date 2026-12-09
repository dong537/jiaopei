# -*- coding: utf-8 -*-
"""中国殡葬网全量抓取：7857 条 / 158 页。
- 同源公开列表接口，POST，不登录不绕验证
- 间隔 0.5-1.0s，超时 25s，失败重试 3 次
- 原始 JSONL 存 raw/zgbznet_full.jsonl，CSV 存 data/zgbznet_full.csv
- 按 id 去重
"""
import csv, json, os, random, time
import requests
import urllib3
urllib3.disable_warnings()

BASE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(BASE, "raw"); DATA = os.path.join(BASE, "data")
os.makedirs(RAW, exist_ok=True); os.makedirs(DATA, exist_ok=True)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
H = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9",
     "Referer": "https://www.zgbznet.com.cn/fwdt.dhtml"}
S = requests.Session(); S.headers.update(H)
API = "https://www.zgbznet.com.cn/zgbzw.publicitylistjson.phtml?sidx=city&sord=asc&rows=50&page={}"

FIELDS = ["source_id","source_name","source_type","record_type","name","org_type",
          "province","city","district","address","phone","service","lng_lat",
          "create_time","dept_id","source_url","fetched_at","note"]

def fetch(page, retries=3):
    for i in range(retries + 1):
        try:
            r = S.post(API.format(page), timeout=25, verify=False)
            if r.status_code in (403, 429) and i < retries:
                time.sleep(4 + i*3); continue
            return r
        except Exception as e:
            if i == retries: raise
            time.sleep(2 + i*2)

def main():
    jsonl = open(os.path.join(RAW, "zgbznet_full.jsonl"), "w", encoding="utf-8")
    rows = {}          # id -> record dict
    total = None; pages = 0
    for page in range(1, 200):
        r = fetch(page)
        try:
            js = json.loads(r.text)
        except Exception:
            print(f"page {page} parse fail, stop"); break
        total = js.get("records", total)
        batch = js.get("rows") or []
        if not batch:
            print(f"page {page} empty, stop"); break
        pages += 1
        for it in batch:
            jsonl.write(json.dumps(it, ensure_ascii=False) + "\n")
            rid = str(it.get("id") or it.get("department_id") or "")
            if not rid or rid in rows: continue
            prov = it.get("province_name","")
            cityn = it.get("city_name","")
            # 直辖市 city_name 是区，普通省是市；统一 province/city/district 尽量不丢信息
            rows[rid] = {
                "source_id": "zgbznet",
                "source_name": "中国殡葬网（民政部）",
                "source_type": "官方机构平台",
                "record_type": "机构",
                "name": it.get("department_name",""),
                "org_type": it.get("department_type",""),
                "province": prov,
                "city": cityn,
                "district": "",
                "address": it.get("address",""),
                "phone": it.get("phone",""),
                "service": it.get("bury_serve","") or "",
                "lng_lat": it.get("lng_lat",""),
                "create_time": it.get("create_time",""),
                "dept_id": it.get("department_id",""),
                "source_url": "https://www.zgbznet.com.cn/gsxq.dhtml?id=" + str(it.get("id","")),
                "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "note": "官方公示点",
            }
        if pages % 20 == 0:
            print(f"... {pages} 页, 已收 {len(rows)} 唯一条 (接口total={total})", flush=True)
        time.sleep(0.5 + random.random()*0.5)
    jsonl.close()
    out = os.path.join(DATA, "zgbznet_full.csv")
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS); w.writeheader()
        for rec in rows.values(): w.writerow(rec)
    print(f"DONE pages={pages} total_api={total} unique={len(rows)} -> {out}")

if __name__ == "__main__":
    main()
