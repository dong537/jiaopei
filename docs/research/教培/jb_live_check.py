# -*- coding: utf-8 -*-
"""
教育宝详情页「实存 + 电话外核」——把平台页变成带日期的外部证据
=================================================================
为什么做：全库 46.8 万主体最大硬伤是「外部核验 0 条」。教育宝每家机构详情页是
**第三方平台方的公开页面**，抓一次得到四样东西：
    ① 该主体在核验日仍公开在架（外部实存，带时间戳）
    ② 页面公示的「联系电话」→ 可与我们主号逐一比对，构成外部核验
    ③ 页面「关于」段里的门店地址 → 可补门店地址
    ④ 认领店铺页自带「最后更新时间」→ 活跃度，可判停更

页面有两种模板，都要算「在线」：
    认领店铺 = 有「最后更新时间」，内容完整
    收录页   = 无更新时间（机构未认领，平台按工商范围自动生成），仍有电话/地址/类目

判定口径：
    在线 = 200 且可见文本 > 300 字且含「联系方式」
    失效 = 403/404/410，或 200 但正文是 19 字节错误页
    异常 = 超时/5xx/其他（不下结论，单独一档）
    「失效」≠「主体注销」，只作负面信号，不写死亡标记。

用法：
    python jb_live_check.py                 # 全量 24,055（断点续跑）
    python jb_live_check.py --limit 40
产物：
    jb_页面核验_v1.tsv    逐 URL 结果（追加写，可断点续跑）
"""
import os, re, sys, time, random, threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import requests

BASE = r"C:\Users\Lenovo\WorkBuddy\2026-12-06-22-26-11\results\教培_信源扩充v2"
V8 = os.path.join(BASE, "教培_全口径主体库_v8.csv")
OUT = os.path.join(BASE, "jb_页面核验_v1.tsv")

WORKERS = 12
TIMEOUT = 20
COLS = ["cid", "url", "http", "状态", "页面类型", "最后更新",
        "页面电话", "页面地址", "关于摘要", "异常"]
UAS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36 Edg/121.0.0.0",
]

_lock = threading.Lock()
_fh = None
_seen = set()
_stat = {"n": 0, "ok": 0, "dead": 0, "odd": 0, "ph": 0, "upd": 0}
_recent = []
_throttle_until = [0.0]

RE_UPD = re.compile(r'datetime="(\d{4}-\d{2}-\d{2})"')
RE_TITLE = re.compile(r"<title>(.*?)</title>", re.S)
RE_TEL = re.compile(r"联系电话\s*([0-9\-— ,，/]{7,60})")
RE_LOC = re.compile(r"位于([^，。；]{4,45})")


def text_of(html):
    b = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", html)
    t = re.sub(r"(?s)<[^>]+>", " ", b)
    t = re.sub(r"&nbsp;|&#\d+;|&amp;", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def parse(url, code, html):
    """→ 状态, 页面类型, 更新时间, 电话, 地址, 摘要, 停业词"""
    if code not in (200,):
        st = "失效" if code in (403, 404, 410) else "异常"
        return st, "", "", "", "", "", ""
    txt = text_of(html)
    if len(txt) < 300:
        return "失效", "空页", "", "", "", "", ""
    upd = ""
    i = html.find("最后更新时间")
    if i > 0:
        m = RE_UPD.search(html, i, i + 600)
        if m:
            upd = m.group(1)
    ptype = "认领店铺" if upd else "收录页"
    if "联系方式" not in txt:
        return "异常", ptype, upd, "", "", txt[:80], ""

    tels, loc, brief = "", "", ""
    m = RE_TEL.search(txt)
    if m:
        raw = m.group(1)
        nums, seen = [], set()
        for tok in re.split(r"[\s,，/]+", raw):
            d = re.sub(r"\D", "", tok)
            if 7 <= len(d) <= 12 and d not in seen:
                seen.add(d); nums.append(d)
            if len(nums) >= 3:
                break
        tels = "|".join(nums)
    m = RE_LOC.search(txt)
    if m:
        loc = m.group(1).strip()
    m = re.search(r"关于(.{2,24}?)\s(.{20,600}?)(课程|联系方式|附近机构|本机构基本)", txt)
    if m:
        brief = m.group(2).strip()[:120]
    return "在线", ptype, upd, tels, loc, brief, ""


def one(cid, url, sess):
    with _lock:
        wait = _throttle_until[0] - time.time()
    if wait > 0:
        time.sleep(min(wait, 30))
    time.sleep(random.uniform(0.15, 0.5))
    code, html, err = 0, "", ""
    for attempt in range(3):
        try:
            r = sess.get(url, timeout=TIMEOUT, allow_redirects=True,
                         headers={"User-Agent": random.choice(UAS),
                                  "Referer": "https://www.jiaoyubao.cn/",
                                  "Accept-Language": "zh-CN,zh;q=0.9"})
            code = r.status_code
            r.encoding = r.apparent_encoding or "utf-8"
            html = r.text
            break
        except Exception as e:
            err = type(e).__name__
            time.sleep(2.0 * (attempt + 1))
    if code == 0:
        return cid, url, 0, "异常", "", "", "", "", "", err
    if code == 403:                    # 限速误伤的可能性，退避后复测一次
        time.sleep(random.uniform(4, 8))
        try:
            r = sess.get(url, timeout=TIMEOUT, headers={"User-Agent": random.choice(UAS)})
            if r.status_code == 200 and len(r.text) > 3000:
                code, html = 200, r.text
        except Exception:
            pass
    st, ptype, upd, tel, loc, brief, _ = parse(url, code, html)
    return cid, url, code, st, ptype, upd, tel, loc, brief, err or ""


def worker(item, sess):
    cid, url = item
    try:
        row = one(cid, url, sess)
    except Exception as e:
        row = (cid, url, 0, "异常", "", "", "", "", "", type(e).__name__)
    with _lock:
        _fh.write("\t".join(str(x).replace("\t", " ").replace("\n", " ") for x in row) + "\n")
        _fh.flush()
        _seen.add(url)
        _stat["n"] += 1
        _recent.append(row[2])
        if len(_recent) > 200:
            _recent.pop(0)
        st = row[3]
        _stat["ok" if st == "在线" else "dead" if st == "失效" else "odd"] += 1
        _stat["ph"] += 1 if row[6] else 0
        _stat["upd"] += 1 if row[5] else 0
        if len(_recent) >= 100 and sum(1 for c in _recent if c == 403) / len(_recent) > 0.25:
            if _throttle_until[0] < time.time() + 20:
                _throttle_until[0] = time.time() + 40
        n = _stat["n"]
        if n % 300 == 0:
            el = time.time() - T0
            rate = n / max(el, 1e-9)
            print(f"  {n:,}/{N:,}  在线{_stat['ok']} 失效{_stat['dead']} 异常{_stat['odd']} "
                  f"有电话{_stat['ph']}  {rate*60:.0f}/min  剩{(N-n)/max(rate,0.01)/60:.0f}min", flush=True)


def main():
    global _fh, N, T0
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])

    print("== 1. 取 URL 清单 ==")
    v = pd.read_csv(V8, dtype=str, low_memory=False).fillna("")
    jb = v[v["教育宝在库"].eq("是")].copy()
    jb["_url"] = jb["教育宝页面"].map(lambda x: str(x).split(" / ")[0].strip())
    jb = jb[jb["_url"].str.startswith("http")]
    items, seen = [], set()
    for cid, url in zip(jb["教育宝cid"], jb["_url"]):
        if url in seen:
            continue
        seen.add(url)
        items.append((str(cid).split(" / ")[0], url))
    print(f"   待核验 {len(items):,} 个详情页")
    if limit:
        items = items[:limit]
    N = len(items)

    done = set()
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            next(f, None)
            for ln in f:
                p = ln.rstrip("\n").split("\t")
                if len(p) >= 2:
                    done.add(p[1])
        print(f"   已完成 {len(done):,}，续跑剩余 {len([1 for _, u in items if u not in done]):,}")
    items = [x for x in items if x[1] not in done]
    if not items:
        print("   全部完成"); return

    print("== 2. 抓取 ==")
    new = not os.path.exists(OUT) or os.path.getsize(OUT) == 0
    _fh = open(OUT, "a", encoding="utf-8", newline="")
    if new:
        _fh.write("\t".join(COLS) + "\n")
    T0 = time.time()
    local = threading.local()

    def run(it):
        if not hasattr(local, "s"):
            local.s = requests.Session()
        worker(it, local.s)

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(run, it) for it in items]
        for _ in as_completed(futs):
            pass
    _fh.close()
    print(f"\n== 完成 ==  在线 {_stat['ok']:,}  失效 {_stat['dead']:,}  异常 {_stat['odd']:,} "
          f"  有公示电话 {_stat['ph']:,}  有更新时间 {_stat['upd']:,}  用时 {(time.time()-T0)/60:.1f} 分钟")


if __name__ == "__main__":
    main()
