#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_latest.py — يبني ملفات الشاشة من data/ بعد تشغيل refresh.py:
    data/latest.json    الأسعار: موازي + رسمي + حالة التأكيد + قسم health
    data/news.json      حتى 12 خبراً (عنوان، رابط، مصدر، تاريخ) + علم 24 ساعة
    data/history.jsonl  سطر واحد فقط عند تغيّر قيمة فعلية في تحديث ناجح

لا يعيد جلب الأسعار: يقرأ ما كتبه refresh.py. الجلب الوحيد هنا للأخبار.
الكتابة تتم فقط عند تغيّر القيم (الأوقات لا تُعدّ تغيّراً).
المكتبة القياسية فقط.

الاستخدام:
    python3 refresh.py && python3 make_latest.py
"""

import html as html_lib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scraper

OBSERVR_ECONOMY_URL = "https://libyaobserver.ly/economy"
TRIPOLI_TZ = timezone(timedelta(hours=2))

# كلمات تدل أن الخبر يخص السوق/الاقتصاد (للتصفية فقط — لا تُخترع عناوين)
AR_MARKET_WORDS = (
    "الدولار", "الموازي", "المركزي", "مصرف", "الذهب", "النفط", "سعر",
    "صرف", "مرتب", "ميزانية", "اقتصاد", "السوق", "الدينار", "العملات",
    "الاحتياطي", "البنك", "النفطي", "الإيراد",
)
EN_MARKET_WORDS = (
    "dollar", "central bank", "cbl", "oil", "gold", "exchange", "rate",
    "budget", "salary", "salaries", "dinar", "market", "bank", "revenue",
    "reserves",
)

MAX_AKHBAR_ITEMS = 8
MAX_OBSERVER_ITEMS = 5
MAX_NEWS_ITEMS = 12
NEWS_WINDOW_HOURS = 24

# أسماء المصارف في مقالات المشهد -> مفاتيح لاتينية ثابتة
BANK_KEYS = {
    "مصرف التجارة والتنمية": "TRADE_DEVELOPMENT",
    "مصرف الوحدة": "WAHDA",
    "مصرف الجمهورية": "JUMHOURIYA",
    "المصرف التجاري الوطني": "NATIONAL_COMMERCIAL",
    "مصرف التنمية (بنغازي)": "DEVELOPMENT_BENGHAZI",
}

# الحقول التي تُعدّ "قيمة" في سجل التاريخ (لا يُضاف سطر إلا إذا تغيّرت)
HISTORY_VALUE_KEYS = ("date", "parallel_usd_cash", "official_usd", "eur",
                      "gold")


def _clean_label(text):
    return re.sub(r"\s+", " ", html_lib.unescape(text or "")).strip()


def _rate_key(row):
    """مفتاح ثابت من صف السعر (عملة + نوع سوق + وصف)."""
    code = row["currency"]
    mtype = row["market_type"]
    desc = row["description"]
    if mtype == "cash":
        if code == "USD":
            if "بنغازي" in desc:
                return "USD_CASH_BENGHAZI"
            if "زليتن" in desc:
                return "USD_CASH_ZLITEN"
            return "USD_CASH"
        return "%s_CASH" % code
    if mtype == "transfer":
        if "تركيا" in desc:
            return "USD_TRANSFER_TURKEY"
        if "دبي" in desc:
            return "USD_TRANSFER_DUBAI"
        return "USD_TRANSFER"
    if mtype == "bank_cheque":
        m = re.search(r"صك\s+(.+)$", desc)
        bank = m.group(1).strip() if m else ""
        return "USD_CHEQUE_" + BANK_KEYS.get(bank, "BANK")
    return "%s_%s" % (code, mtype.upper())


def _observed_date(observed_at):
    """'2026-12-04T12:33:10+02:00' -> '2026-12-04 12:33'."""
    if not observed_at:
        return ""
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", observed_at)
    return "%s %s" % (m.group(1), m.group(2)) if m else observed_at[:10]


# ------------------------------------------------------------ الموازي
def build_parallel(store):
    """قسم الموازي من rates.json (آخر قيمة صالحة، مع حالتها)."""
    if not store or not store.get("rates"):
        return None
    status = store.get("status", "stale")
    src = store.get("source")
    src_url = store.get("source_url")
    rates = []
    seen = {}
    for row in store["rates"]:
        try:
            value = float(row["rate"])
        except (KeyError, TypeError, ValueError):
            continue
        key = _rate_key(row)
        if key in seen:
            seen[key] += 1
            key = "%s_%d" % (key, seen[key])
        else:
            seen[key] = 1
        rates.append({
            "key": key,
            "label": row["description"],
            "value": value,
            "detail": _observed_date(row.get("observed_at")),
            "observed_at": row.get("observed_at"),
            "source": row.get("source") or src,
            "url": row.get("url") or src_url,
            "status": row.get("status", status),
            "stale": bool(row.get("stale", status != "confirmed")),
        })

    metals = store.get("metals") or {}
    metal_defs = [
        ("gold_18k_per_gram", "GOLD_18K", "ذهب عيار 18 (غرام)"),
        ("gold_21k_per_gram", "GOLD_21K", "ذهب عيار 21 (غرام)"),
        ("gold_mint_per_gram", "GOLD_MINT", "ذهب مسبوك (غرام)"),
        ("silver_turkish_per_gram", "SILVER_TURKISH",
         "فضة تركية مسبوكة (غرام)"),
    ]
    for field, key, label in metal_defs:
        if field in metals:
            rates.append({
                "key": key,
                "label": label,
                "value": float(metals[field]),
                "detail": "دينار ليبي/غرام — "
                          + _observed_date(metals.get("observed_at")),
                "observed_at": metals.get("observed_at"),
                "source": src,
                "url": src_url,
                "status": status,
                "stale": status != "confirmed",
            })

    return {
        "status": status,
        "stale": status != "confirmed",
        "source": src,
        "article_url": src_url,
        "article_title": store.get("article_title"),
        "last_sync_at": store.get("last_sync_at"),
        "checked_at": store.get("checked_at"),
        "rates": rates,
    }


def build_parallel_check(store):
    """سبب الحالة: أرقام المصدرين والفرق وأسباب التأكيد أو الرفض."""
    if not store or not store.get("confirmation"):
        return None
    conf = store["confirmation"]
    return {
        "status": store.get("status"),
        "primary": conf.get("primary"),
        "reference": conf.get("reference"),
        "difference": conf.get("difference"),
        "tolerance": conf.get("tolerance"),
        "reject_above": conf.get("reject_above"),
        "reasons": conf.get("reasons", []),
    }


def _reference_usd(parallel):
    """سعر الدولار الكاش (طرابلس) كمرجع، أو None."""
    if not parallel:
        return None
    for rate in parallel["rates"]:
        if rate["key"] == "USD_CASH":
            return rate["value"]
    return None


# ------------------------------------------------------------ الرسمي
def build_official(store):
    """قسم الرسمي من نشرة مصرف ليبيا المركزي (central-bank.json)."""
    if not store or not store.get("rates"):
        return None
    rates = []
    for row in store["rates"]:
        try:
            published = row.get("published") or {}
            rates.append({
                "code": row["currency"],
                "name": row["description"],
                "unit": int(row["unit_size"]),
                "average": float(published.get("average", row["rate"])),
                "buy": float(published.get("buy", row["buy"])),
                "sell": float(published.get("sell", row["sell"])),
                "per_unit": float(row["rate"]),
            })
        except (KeyError, TypeError, ValueError):
            continue
    if not rates:
        return None
    return {
        "effective_date": store.get("effective_date"),
        "source": store.get("source"),
        "url": store.get("source_url"),
        "stale": bool(store.get("stale")),
        "rates": rates,
    }


# ------------------------------------------------------------ الأخبار
def _akhbar_listing_items(listing_html):
    """كل عناصر قائمة اقتصاد المشهد: (العنوان، الرابط)."""
    items = re.findall(
        r'<li class="post-item([^"]*)">.*?<a aria-label="([^"]+)" '
        r'href="(https://www\.libyaakhbar\.com/business-news/\d+\.html)"',
        listing_html, re.S)
    return [(_clean_label(t), u) for _c, t, u in items]


def _akhbar_article_date(article_html):
    """تاريخ نشر مقال المشهد (datePublished) -> 'YYYY-MM-DD' أو None."""
    m = re.search(r'datePublished"\s*:\s*"([^"]+)"', article_html)
    return m.group(1)[:10] if m else None


def _observer_listing_items(listing_html):
    """عناوين قسم الاقتصاد في Libya Observer: (العنوان، الرابط)."""
    seen = set()
    items = []
    for url, title in re.findall(
            r'href="(https://libyaobserver\.ly/economy/[^"]+)"[^>]*>'
            r"([^<]{25,140})<",
            listing_html):
        title = _clean_label(title)
        if url in seen or len(title) < 25:
            continue
        seen.add(url)
        items.append((title, url))
    return items


def _observer_article_date(article_html):
    """أول <time class=\"entry-date published updated\"> -> 'YYYY-MM-DD'."""
    m = re.search(
        r'<time class="entry-date published updated"[^>]*'
        r'datetime="(\d{4}-\d{2}-\d{2})',
        article_html)
    if m:
        return m.group(1)
    m = re.search(r'datetime="(\d{4}-\d{2}-\d{2})', article_html)
    return m.group(1) if m else None


def _is_market_news(title, words):
    low = title.lower()
    return any(w.lower() in low for w in words)


def fetch_news():
    """يجلب أخباراً اقتصادية من صفحات قوائم حقيقية.
    يعيد (العناصر، نجح_أي_مصدر). كل عنصر: title, link, source, date."""
    items = []
    seen_links = set()
    any_ok = False

    # 1) المشهد — قسم الاقتصاد (عربي)
    try:
        listing = scraper.fetch(scraper.AKHBAR_LIST_URL)
        any_ok = True
        picked = 0
        for title, link in _akhbar_listing_items(listing):
            if picked >= MAX_AKHBAR_ITEMS:
                break
            if not _is_market_news(title, AR_MARKET_WORDS):
                continue
            if link in seen_links:
                continue
            seen_links.add(link)
            date = None
            try:
                date = _akhbar_article_date(scraper.fetch(link))
            except Exception:  # noqa: BLE001 - بلا تاريخ أفضل من لا خبر
                pass
            items.append({"title": title, "link": link,
                          "source": "المشهد", "date": date})
            picked += 1
        print(f"[news] akhbar: {picked} items")
    except Exception as exc:  # noqa: BLE001
        print(f"[news] akhbar listing FAILED: {scraper.error_code(exc)}",
              file=sys.stderr)

    # 2) Libya Observer — قسم الاقتصاد (إنجليزي)
    try:
        listing = scraper.fetch(OBSERVR_ECONOMY_URL)
        any_ok = True
        picked = 0
        for title, link in _observer_listing_items(listing):
            if picked >= MAX_OBSERVER_ITEMS or len(items) >= MAX_NEWS_ITEMS:
                break
            if not _is_market_news(title, EN_MARKET_WORDS):
                continue
            if link in seen_links:
                continue
            seen_links.add(link)
            date = None
            try:
                date = _observer_article_date(scraper.fetch(link))
            except Exception:  # noqa: BLE001
                pass
            items.append({"title": title, "link": link,
                          "source": "Libya Observer", "date": date})
            picked += 1
        print(f"[news] observer: {picked} items")
    except Exception as exc:  # noqa: BLE001
        print(f"[news] observer listing FAILED: {scraper.error_code(exc)}",
              file=sys.stderr)

    return items[:MAX_NEWS_ITEMS], any_ok


def _date_to_dt(day):
    """'YYYY-MM-DD' -> بداية ذلك اليوم في طرابلس. None إذا لم يُعرف."""
    if not day:
        return None
    try:
        d = datetime.strptime(day[:10], "%Y-%m-%d")
    except ValueError:
        return None
    return d.replace(tzinfo=TRIPOLI_TZ)


def build_news_doc(items):
    """يضيف علم 24 ساعة: لا عنصر أحدث من 24 ساعة."""
    newest = None
    for it in items:
        dt = _date_to_dt(it.get("date"))
        if dt and (newest is None or dt > newest):
            newest = dt
    now = datetime.now(timezone.utc)
    within = newest is not None and (
        now - newest <= timedelta(hours=NEWS_WINDOW_HOURS))
    return {
        "count": len(items),
        "newest_date": newest.date().isoformat() if newest else None,
        "newer_than_24h": within,
        "flag": None if within else "no_item_newer_than_24h",
        "items": items,
    }


# ------------------------------------------------------------ التاريخ
def _last_history():
    path = os.path.join(scraper.DATA_DIR, "history.jsonl")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        lines = [ln for ln in fh.read().splitlines() if ln.strip()]
    return json.loads(lines[-1]) if lines else None


def append_history(record):
    """سطر واحد فقط إذا تغيّرت إحدى القيم المحددة عن آخر سطر."""
    if all(record.get(k) is None for k in HISTORY_VALUE_KEYS):
        return False
    last = _last_history()
    if last is not None and all(
            last.get(k) == record.get(k) for k in HISTORY_VALUE_KEYS):
        return False
    path = os.path.join(scraper.DATA_DIR, "history.jsonl")
    os.makedirs(scraper.DATA_DIR, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return True


def _value_of(rows, key):
    for r in rows or []:
        if r["key"] == key:
            return r["value"]
    return None


# ------------------------------------------------------------ رئيسي
def main():
    rates_store = scraper.load_cache("rates.json")
    central_store = scraper.load_cache("central-bank.json")
    parallel = build_parallel(rates_store)
    official = build_official(central_store)
    if parallel is None and official is None:
        print("[latest] FAILED: no usable data in data/; "
              "latest.json left untouched", file=sys.stderr)
        return 1

    now = scraper.now_iso()

    # الأخبار: إذا فشل كل المصادر نُبقي الملف القديم كما هو
    items, news_ok = fetch_news()
    news_changed = False
    news_doc = None
    if news_ok:
        news_doc = build_news_doc(items)
        news_doc_full = dict(news_doc, generated_at=now)
        news_changed = scraper.save_if_changed("news.json", news_doc_full)
    else:
        print("[news] all sources failed; news.json kept", file=sys.stderr)
    news_within = (news_doc["newer_than_24h"] if news_doc
                   else (scraper.load_cache("news.json") or {}).get(
                       "newer_than_24h"))

    parallel_stale = parallel is None or parallel["stale"]
    official_stale = official is None or official["stale"]
    n_parallel = len(parallel["rates"]) if parallel else 0
    n_official = len(official["rates"]) if official else 0
    health = {
        "generated_at": now,
        "stale": bool(parallel_stale or official_stale),
        "parallel_status": parallel["status"] if parallel else "unavailable",
        "parallel_count": n_parallel,
        "official_count": n_official,
        "official_effective_date": official["effective_date"]
        if official else None,
        "news_count": len(items),
        "news_within_24h": bool(news_within),
        "sources": [
            {"name": "libyaakhbar.com", "role": "parallel primary",
             "ok": bool(parallel) and not parallel_stale},
            {"name": "libyandinars.com", "role": "parallel reference",
             "ok": bool((rates_store or {}).get("confirmation", {})
                        .get("reference", {}).get("ok"))},
            {"name": "cbl.gov.ly", "role": "official",
             "ok": bool(official) and not official_stale},
            {"name": "news", "role": "news", "ok": news_ok},
        ],
    }

    latest = {"generated_at": now, "stale": health["stale"],
              "health": health}
    if parallel:
        latest["parallel"] = parallel
        latest["parallel_check"] = build_parallel_check(rates_store)
    if official:
        latest["official"] = official
    ref_usd = _reference_usd(parallel)
    if ref_usd is not None:
        latest["reference_usd"] = ref_usd

    latest_changed = scraper.save_if_changed("latest.json", latest)

    usd_cash = _value_of(parallel and parallel["rates"], "USD_CASH")
    usd_off = next((r["average"] for r in (official or {}).get("rates", [])
                    if r["code"] == "USD"), None)
    eur_off = next((r["average"] for r in (official or {}).get("rates", [])
                    if r["code"] == "EUR"), None)
    gold = _value_of(parallel and parallel["rates"], "GOLD_18K")
    history_changed = append_history({
        "date": official["effective_date"] if official else None,
        "parallel_usd_cash": usd_cash,
        "official_usd": usd_off,
        "eur": eur_off,
        "gold": gold,
    })

    print(f"[latest] parallel={n_parallel} official={n_official} "
          f"stale={health['stale']} changed={latest_changed}")
    print(f"    USD cash={usd_cash} official USD avg={usd_off} "
          f"effective={official['effective_date'] if official else '-'}")
    print(f"[news] {len(items)} items changed={news_changed} "
          f"within_24h={bool(news_within)}")
    print(f"[history] appended={history_changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
