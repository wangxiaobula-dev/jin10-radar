#!/usr/bin/env python3
"""金十快訊雷達 fetch script (stdlib only).

Fetches free public flash-news endpoints from 金十 / 鉅亨網 / 新浪財經,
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


def fetch_sina():
    url = ("https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size=30"
           "&zhibo_id=152&tag_id=0&dire=f&dpc=1&pagesize=30")
    payload = http_get_json(url, {"Referer": "https://finance.sina.com.cn/"})
    rows = (((payload.get("result") or {}).get("data") or {})
            .get("feed") or {}).get("list") or []
    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        text = clean_text(row.get("rich_text") or "")
        if not text:
            continue
        items.append({
            "title": text[:160],
            "time": parse_time(row.get("create_time")),
            "important": bool(row.get("is_focus")) or int(row.get("top_value") or 0) > 0,
            "source": "新浪財經",
        })
    return items


FETCHERS = [
    ("金十", fetch_jin10),
    ("鉅亨網", fetch_cnyes),
    ("新浪財經", fetch_sina),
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


# ---------- 未來事件 ----------
# 內建已知官方排程（2026-12-21 查證），以官方公布為準。
# 美國數據 08:30 ET：冬令台北 21:30、夏令 20:30；FOMC 14:00 ET：台北隔日 03:00/02:00。
def _et830(d):
    # US DST 2027: Mar 14 - Nov 7
    dst = "2027-03-14" <= d < "2027-11-07"
    return f"{d} {'20:30' if dst else '21:30'}"

def _fomc(d):
    dst = "2027-03-14" <= d < "2027-11-07"
    nxt = (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    return f"{nxt} {'02:00' if dst else '03:00'}"

EVENTS = []
for _d in ["2027-01-08","2027-02-05","2027-03-05","2027-04-02","2027-05-07","2027-06-04","2027-07-02","2027-08-06","2027-09-03","2027-10-08","2027-11-05","2027-12-03"]:
    EVENTS.append((_et830(_d), "美國非農就業報告", "美國數據", "高", "就業強弱牽動降息預期，美股與 SOX 波動放大，台股隔日跟著反應。", "美國勞工統計局 BLS 官方排程"))
for _d in ["2027-01-13","2027-02-11","2027-03-10","2027-04-13","2027-05-12","2027-06-10","2027-07-14","2027-08-11","2027-09-14","2027-10-14","2027-11-10","2027-12-10"]:
    EVENTS.append((_et830(_d), "美國 CPI 消費者物價指數", "美國數據", "高", "通膨超預期壓抑降息想像，美債殖利率與 SOX 首當其衝。", "美國勞工統計局 BLS 官方排程"))
for _d in ["2026-12-23","2027-01-28","2027-02-25","2027-03-31","2027-04-29","2027-05-27","2027-06-25","2027-07-29","2027-08-25","2027-09-30","2027-10-28","2027-11-24","2027-12-22"]:
    EVENTS.append((_et830(_d), "美國 PCE 物價指數", "美國數據", "高", "聯準會最看重的通膨指標，直接影響利率路徑與美股估值。", "美國經濟分析局 BEA 官方排程"))
for _d, _sep in [("2027-01-27",0),("2027-03-17",1),("2027-04-28",0),("2027-06-09",1),("2027-07-28",0),("2027-09-15",1),("2027-11-17",1)]:
    EVENTS.append((_fomc(_d), "FOMC 利率決議" + ("＋點陣圖" if _sep else ""), "FOMC", "高", "利率決議與主席記者會，全球資金方向定調，台股隔日開盤反應。", "聯準會官方排程（暫定，以官方為準）"))
EVENTS.append(("2027-10-27 02:00", "FOMC 政策策略會議（無利率決議）", "FOMC", "中", "討論政策框架不投票，留意會後訊息對利率預期的影響。", "聯準會官方排程（暫定，以官方為準）"))
for _d in ["2027-03-18","2027-06-17","2027-09-23","2027-12-16"]:
    EVENTS.append((f"{_d} 16:30", "台灣央行理監事會議", "台灣央行", "高", "政策利率與房市信用管制，影響台股金融、營建與資金面。", "中央銀行 2026-12-17 公告預定日期"))
EVENTS += [
    ("2027-01-06 09:00", "CES 2027（1/6–1/9，拉斯維加斯）", "展覽", "中", "AI 與消費電子新品發表，台股供應鏈題材資金進場時間表。", "主辦單位公布日期"),
    ("2027-03-15 09:00", "NVIDIA GTC 2027（3/15–3/18，聖荷西）", "展覽", "高", "輝達 AI 平台路線圖，SOX 與台股 AI 供應鏈最重要題材窗口。", "主辦單位公布日期"),
    ("2027-06-01 09:00", "COMPUTEX 2027（6/1–6/4，台北）", "展覽", "高", "全球 AI 硬體大展在台北，台股電子族群題材最集中。", "主辦單位公布日期"),
    ("2027-01-08 13:30", "台積電 12 月營收公布", "法說財報", "中", "月營收驗證 AI 需求，影響台股電子與 SOX 情緒。", "台積電財務行事曆"),
    (None, "台積電 Q4 法說會（日期待公布，預估 1 月下旬）", "法說財報", "高", "財測與資本支出定調 AI 供應鏈，台股權值與 SOX 同步反應。", "公司尚未公告，待公布"),
]
# 台股休市日（證交所 116 年市場開休市日期公告）
_TW_HOLIDAYS = [
    ("2027-01-01", "台股休市・元旦", "中"),
    ("2027-02-02", "台股封關期間・僅辦理交割（2/2–2/3 不交易）", "高"),
    ("2027-02-04", "台股休市・農曆春節（2/4–2/10，2/11 開紅盤）", "高"),
    ("2027-03-01", "台股休市・和平紀念日補假", "中"),
    ("2027-04-05", "台股休市・兒童節及民族掃墓節（4/5–4/6）", "中"),
    ("2027-04-30", "台股休市・勞動節補假", "中"),
    ("2027-06-09", "台股休市・端午節", "中"),
    ("2027-09-15", "台股休市・中秋節", "中"),
    ("2027-09-28", "台股休市・教師節", "中"),
    ("2027-10-11", "台股休市・國慶日補假", "中"),
    ("2027-10-25", "台股休市・台灣光復紀念日", "中"),
    ("2027-12-24", "台股休市・行憲紀念日補假", "中"),
    ("2027-12-31", "台股休市・2028 元旦補假（12/30 年終封關）", "中"),
]
for _d, _name, _level in _TW_HOLIDAYS:
    EVENTS.append((f"{_d} 09:00", _name, "休市日", _level,
                   "台股休市，美股照常開盤，留意長假期間隔夜國際消息累積、開盤一次反應。",
                   "臺灣證券交易所 116 年市場開休市日期公告"))
# 美股休市日（NYSE 2027 Holidays & Trading Hours）
_US_HOLIDAYS = [
    ("2027-01-01", "美股休市・New Year's Day"),
    ("2027-01-18", "美股休市・Martin Luther King Jr. Day"),
    ("2027-02-15", "美股休市・Presidents' Day"),
    ("2027-03-26", "美股休市・Good Friday"),
    ("2027-05-31", "美股休市・Memorial Day"),
    ("2027-06-18", "美股休市・Juneteenth（補假）"),
    ("2027-07-05", "美股休市・Independence Day（補假）"),
    ("2027-09-06", "美股休市・Labor Day"),
    ("2027-11-25", "美股休市・Thanksgiving"),
    ("2027-11-26", "美股提前收盤・感恩節次日（台北 11/27 凌晨 02:00 收）"),
    ("2027-12-24", "美股休市・Christmas（補假）"),
]
for _d, _name in _US_HOLIDAYS:
    EVENTS.append((f"{_d} 21:30", _name, "休市日", "中",
                   "美股休市無隔夜指引，台股次日走勢看亞股與台指期夜盤，量能通常較清淡。",
                   "NYSE Holidays & Trading Hours 官方行事曆"))

def write_events(now):
    horizon = now + timedelta(days=180)
    out = []
    for dt_s, name, cat, level, impact, source in EVENTS:
        if dt_s is None:
            out.append({"datetime": None, "date": None, "name": name, "category": cat,
                        "level": level, "impact": impact, "source": source, "status": "待公布"})
            continue
        dt = datetime.strptime(dt_s, "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI)
        if dt < now - timedelta(hours=12) or dt > horizon:
            continue
        out.append({"datetime": dt_s, "date": dt_s[:10], "name": name, "category": cat,
                    "level": level, "impact": impact, "source": source, "status": "已排程"})
    out.sort(key=lambda e: e["datetime"] or "9999")
    week = [e for e in out if e["datetime"] and
            now <= datetime.strptime(e["datetime"], "%Y-%m-%d %H:%M").replace(tzinfo=TAIPEI) <= now + timedelta(days=7)]
    high_week = [e for e in week if e["level"] == "高"]
    payload = {
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "timezone": "Asia/Taipei",
        "next_7d_high": len(high_week),
        "top_event": (high_week or week or out[:1] or [None])[0],
        "events": out,
        "note": "事件日期來自官方排程與主辦單位公布，以官方公布為準；未確認者標待公布。非投資建議。",
    }
    (OUT.parent / "events.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote events.json events={len(out)} next7d_high={len(high_week)}")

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
    try:
        write_events(now)
    except Exception as exc:
        print(f"events FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
