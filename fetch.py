#!/usr/bin/env python3
"""金十快訊雷達 fetch script (stdlib only).

Fetches free public flash-news endpoints from 金十 / 鉅亨網 / 華爾街見聞,
filters important items, applies rule-based 利多/利空/中性 labels,
dedupes similar titles across sources, writes data.json.
Each source failure is tolerated; health is recorded in data.json.
"""
import json
import re
import sys
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from html import unescape
from pathlib import Path

TAIPEI = timezone(timedelta(hours=8))
OUT = Path(__file__).resolve().parent / "data.json"
UA = "Mozilla/5.0 (compatible; Jin10Radar/1.0)"

KEYWORDS = [
    "fed", "fomc", "聯準會", "聯邦儲備", "鮑威爾", "powell", "降息", "升息", "利率",
    "cpi", "pce", "非農", "通膨", "通脹", "失業率", "gdp",
    "川普", "特朗普", "trump", "關稅", "tariff", "貿易戰",
    "台積電", "tsmc", "半導體", "晶片", "芯片", "輝達", "英偉達", "nvidia",
    "央行", "中央銀行", "lpr", "逆回購",
    "地緣", "戰爭", "襲擊", "導彈", "飛彈", "無人機", "荷姆茲", "霍爾木茲",
    "紅海", "伊朗", "以色列", "烏克蘭", "俄羅斯", "停火",
    "原油", "油價", "黃金", "金價", "美元指數", "美債", "殖利率", "收益率",
    "台股", "加權指數", "櫃買", "外資", "法人", "法說", "財報", "營收",
    "美股", "納斯達克", "納指", "標普", "sox", "費半", "道瓊",
    "出口管制", "制裁", "ai", "人工智慧",
]

BULLISH = [
    "上漲", "漲逾", "大漲", "走高", "創新高", "降息", "寬鬆", "利多", "強勁",
    "超預期", "優於預期", "成長", "增長", "回升", "反彈", "突破", "買超",
    "停火", "協議", "放寬", "刺激", "擴大內需",
]
BEARISH = [
    "下跌", "跌逾", "大跌", "走低", "創新低", "升息", "緊縮", "利空", "疲軟",
    "低於預期", "衰退", "下滑", "襲擊", "戰爭", "制裁", "管制", "禁令",
    "賣超", "警告", "風險", "危機", "違約", "裁員", "關稅",
]


def http_get_json(url, headers=None, timeout=20):
    h = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw)


_converter = None


def to_traditional(s):
    """Simplified -> Traditional (Taiwan) via OpenCC; install on first use."""
    global _converter
    if _converter is False:
        return s
    if _converter is None:
        try:
            from opencc import OpenCC
        except ImportError:
            import subprocess
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q",
                 "--break-system-packages", "opencc-python-reimplemented"],
                check=False, timeout=180, capture_output=True)
            try:
                from opencc import OpenCC
            except ImportError:
                _converter = False
                return s
        _converter = OpenCC("s2twp")
    return _converter.convert(s)


def clean_text(s):
    if not s:
        return ""
    s = re.sub(r"<[^>]+>", " ", str(s))
    s = unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    try:
        s = to_traditional(s)
    except Exception:
        pass
    return s


def parse_time(value):
    """Return aware datetime in Taipei time, or None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:  # milliseconds
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(TAIPEI)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(value).strip()
    if s.isdigit():
        return parse_time(int(s))
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=TAIPEI)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TAIPEI)
        return dt.astimezone(TAIPEI)
    except ValueError:
        return None


def is_important(text, flagged):
    if flagged:
        return True
    low = text.lower()
    return any(k in low for k in KEYWORDS)


def sentiment_of(text):
    bull = sum(text.count(w) for w in BULLISH)
    bear = sum(text.count(w) for w in BEARISH)
    if bull > bear:
        return "利多"
    if bear > bull:
        return "利空"
    return "中性"


def impact_of(text, sentiment):
    low = text.lower()
    if any(k in low for k in ("台積電", "tsmc", "半導體", "晶片", "芯片", "輝達", "英偉達", "nvidia", "sox", "費半")):
        scope = "半導體／SOX 與台股電子"
    elif any(k in low for k in ("台股", "加權指數", "櫃買", "外資")):
        scope = "台股"
    elif any(k in low for k in ("fed", "fomc", "聯準會", "cpi", "pce", "非農", "美債", "殖利率")):
        scope = "美股估值與利率預期"
    elif any(k in low for k in ("原油", "油價", "荷姆茲", "霍爾木茲", "紅海", "伊朗", "襲擊", "戰爭")):
        scope = "油價與避險情緒"
    elif any(k in low for k in ("央行", "lpr", "人民幣")):
        scope = "中國／港股情緒"
    else:
        scope = "整體市場情緒"
    if sentiment == "利多":
        return f"規則式標記：對{scope}偏利多，仍看市場是否認同。"
    if sentiment == "利空":
        return f"規則式標記：對{scope}偏利空，仍看市場是否認同。"
    return f"規則式標記：對{scope}影響中性，留意後續佐證。"


def fetch_jin10():
    url = "https://flash-api.jin10.com/get_flash_list?channel=-8200&vip=1"
    headers = {
        "x-app-id": "bVBF4FyRTn5NJF5n",
        "x-version": "1.0.0",
        "Origin": "https://www.jin10.com",
        "Referer": "https://www.jin10.com/",
    }
    payload = http_get_json(url, headers)
    rows = payload.get("data") or []
    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        data = row.get("data") or {}
        text = clean_text(data.get("content") or data.get("title") or "")
        if not text:
            continue
        items.append({
            "title": text[:160],
            "time": parse_time(row.get("time")),
            "important": bool(row.get("important")),
            "source": "金十",
        })
    return items


def fetch_cnyes():
    items = []
    for category in ("headline", "tw_stock"):
        url = f"https://api.cnyes.com/media/api/v1/newslist/category/{category}?page=1&limit=20"
        payload = http_get_json(url, {"Referer": "https://news.cnyes.com/"})
        rows = ((payload.get("items") or {}).get("data")) or []
        for row in rows:
            if not isinstance(row, dict):
                continue
            text = clean_text(row.get("title") or "")
            if not text:
                continue
            items.append({
                "title": text[:160],
                "time": parse_time(row.get("publishAt")),
                "important": category == "headline",
                "source": "鉅亨網",
            })
    return items


def fetch_wallstcn():
    url = "https://api-one.wallstcn.com/apiv1/content/lives?channel=global-channel&limit=30"
    payload = http_get_json(url, {"Referer": "https://wallstreetcn.com/"})
    data = payload.get("data") or {}
    rows = data.get("items") or data.get("lives") or []
    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        text = clean_text(row.get("title") or row.get("content_text") or row.get("content") or "")
        if not text:
            continue
        score = row.get("score")
        flagged = bool(row.get("importance")) or (isinstance(score, (int, float)) and score >= 2)
        items.append({
            "title": text[:160],
            "time": parse_time(row.get("display_time") or row.get("created_at")),
            "important": flagged,
            "source": "華爾街見聞",
        })
    return items


FETCHERS = [
    ("金十", fetch_jin10),
    ("鉅亨網", fetch_cnyes),
    ("華爾街見聞", fetch_wallstcn),
]


def normalize_title(t):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", t.lower())


def similar(a, b):
    na, nb = normalize_title(a), normalize_title(b)
    if not na or not nb:
        return False
    if na in nb or nb in na:
        return min(len(na), len(nb)) >= 10
    return SequenceMatcher(None, na, nb).ratio() >= 0.55


def dedupe(items):
    merged = []
    for item in items:
        found = None
        for m in merged:
            if similar(item["title"], m["title"]):
                found = m
                break
        if found is None:
            merged.append({
                "title": item["title"],
                "time": item["time"],
                "important": item["important"],
                "sources": [item["source"]],
            })
        else:
            if item["source"] not in found["sources"]:
                found["sources"].append(item["source"])
            found["important"] = found["important"] or item["important"]
            if item["time"] and (found["time"] is None or item["time"] > found["time"]):
                found["time"] = item["time"]
            if len(item["title"]) > len(found["title"]):
                found["title"] = item["title"]
    return merged


def main():
    now = datetime.now(TAIPEI)
    cutoff = now - timedelta(hours=12)
    health = []
    collected = []
    for name, fn in FETCHERS:
        try:
            raw = fn()
            kept = [i for i in raw if is_important(i["title"], i["important"])]
            collected.extend(kept)
            health.append({"name": name, "ok": True, "fetched": len(raw), "kept": len(kept), "error": None})
            print(f"{name}: fetched={len(raw)} kept={len(kept)}")
        except Exception as exc:  # tolerate per-source failure
            health.append({"name": name, "ok": False, "fetched": 0, "kept": 0,
                           "error": f"{type(exc).__name__}: {exc}"[:200]})
            print(f"{name}: FAILED {type(exc).__name__}: {exc}", file=sys.stderr)

    # Keep last 12h when timestamp known; unknown-time items kept but sorted last.
    recent = [i for i in collected if i["time"] is None or i["time"] >= cutoff]
    merged = dedupe(recent)
    merged.sort(key=lambda m: m["time"] or datetime.min.replace(tzinfo=TAIPEI), reverse=True)
    merged = merged[:60]

    items_out = []
    counts = {"利多": 0, "利空": 0, "中性": 0}
    for m in merged:
        sent = sentiment_of(m["title"])
        counts[sent] += 1
        items_out.append({
            "time": m["time"].strftime("%Y-%m-%d %H:%M") if m["time"] else None,
            "title": m["title"],
            "sentiment": sent,
            "important": m["important"],
            "sources": m["sources"],
            "corroboration": len(m["sources"]),
            "impact": impact_of(m["title"], sent),
        })

    if counts["利空"] > counts["利多"]:
        mood = "消息面偏利空"
    elif counts["利多"] > counts["利空"]:
        mood = "消息面偏利多"
    else:
        mood = "消息面中性"

    payload = {
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "timezone": "Asia/Taipei",
        "window_hours": 12,
        "mood": mood,
        "counts": counts,
        "sources": health,
        "items": items_out,
        "note": "免費公開層快訊（金十 PLUS 付費內容看不到）；規則式利多/利空標記，消息解讀非投資建議。",
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {OUT} items={len(items_out)} counts={counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
