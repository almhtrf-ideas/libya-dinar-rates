#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_latest.py — يبني ملفي بيانات الشاشة الحية من نفس مصادر API الدينار:
    data/latest.json  (الأسعار: موازي + رسمي، بالصيغة التي تقرأها الشاشة)
    data/news.json    (أخبار اقتصادية مؤثرة في السوق، عناوين وروابط حقيقية)

يعيد استخدام جالبات scraper.py (المشهد + مصرف ليبيا المركزي) — لا كود
جلب مكرر، والمكتبة القياسية فقط.

قاعدة ذهبية: لا نخترع أي سعر ولا عنواناً ولا رابطاً. كل رقم يأتي من
صفحة تم جلبها فعلاً، وكل خبر عنوانه ورابطه موجودان فعلاً في صفحة
قائمة تم جلبها. عند فشل مصدر نستخدم آخر نسخة محفوظة (أقل من 24 ساعة)
من data/rates.json أو data/central-bank.json، وإن تعذّر ذلك يُحذف
القسم ويُكتب الملف بالقسم الآخر فقط. إذا لم يتوفر أي سعر إطلاقاً
لا نكتب ملف latest.json جديداً ونخرج برمز 1.

الاستخدام:
    python3 refresh.py && python3 make_latest.py
يكتب:
    data/latest.json
    data/news.json
"""

import html as html_lib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scraper

OBSERVR_ECONOMY_URL = "https://libyaobserver.ly/economy"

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

# أسماء المصارف في مقالات المشهد -> مفاتيح لاتينية ثابتة
BANK_KEYS = {
    "مصرف التجارة والتنمية": "TRADE_DEVELOPMENT",
    "مصرف الوحدة": "WAHDA",
    "مصرف الجمهورية": "JUMHOURIYA",
    "المصرف التجاري الوطني": "NATIONAL_COMMERCIAL",
    "مصرف التنمية (بنغازي)": "DEVELOPMENT_BENGHAZI",
}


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


def build_parallel():
    """يبني قسم parallel من المشهد (أو المرجع الاحتياطي / الكاش)."""
    try:
        snap = scraper.scrape_parallel()
    except Exception as exc:  # noqa: BLE001
        print(f"[parallel] fetch FAILED: {exc}", file=sys.stderr)
        snap = scraper.load_cache("rates.json")
        if not snap:
            print("[parallel] no usable cache", file=sys.stderr)
            return None
        age = scraper._age_hours(snap.get("last_sync_at"))
        if age is None or age > 24:
            print("[parallel] cache too old (%.1f h)" % (age or -1),
                  file=sys.stderr)
            return None
        print("[parallel] using cached snapshot "
              f"({snap.get('last_sync_at')})")

    url = snap.get("source_url") or scraper.MUSHIR_URL
    title = None
    if "libyaakhbar.com" in url:
        try:
            listing = scraper.fetch(scraper.AKHBAR_LIST_URL)
            found_url, found_title = scraper.find_latest_price_article(listing)
            if found_url == url:
                title = found_title
        except Exception:  # noqa: BLE001
            pass
    if not title:
        try:
            title = _clean_label(
                re.search(r"<title>(.*?)</title>", scraper.fetch(url),
                          re.S | re.I).group(1))
        except Exception:  # noqa: BLE001
            title = "أسعار السوق الموازي"
    title = _clean_label(title)

    rates = []
    seen_keys = {}
    for row in snap.get("rates", []):
        try:
            value = float(row["rate"])
        except (KeyError, TypeError, ValueError):
            continue
        key = _rate_key(row)
        if key in seen_keys:
            seen_keys[key] += 1
            key = "%s_%d" % (key, seen_keys[key])
        else:
            seen_keys[key] = 1
        rates.append({
            "key": key,
            "label": row["description"],
            "value": value,
            "detail": _observed_date(row.get("observed_at")),
        })

    metals = snap.get("metals") or {}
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
            })

    if not rates:
        print("[parallel] no rates parsed", file=sys.stderr)
        return None
    return {
        "article_url": url,
        "article_title": title,
        "rates": rates,
    }


def build_official():
    """يبني قسم official من نشرة مصرف ليبيا المركزي (أو الكاش)."""
    try:
        snap = scraper.scrape_official()
    except Exception as exc:  # noqa: BLE001
        print(f"[official] fetch FAILED: {exc}", file=sys.stderr)
        snap = scraper.load_cache("central-bank.json")
        if not snap:
            print("[official] no usable cache", file=sys.stderr)
            return None
        age = scraper._age_hours(snap.get("last_sync_at"))
        if age is None or age > 24:
            print("[official] cache too old (%.1f h)" % (age or -1),
                  file=sys.stderr)
            return None
        print("[official] using cached bulletin "
              f"({snap.get('last_sync_at')})")

    rates = []
    for row in snap.get("rates", []):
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
        print("[official] no rates parsed", file=sys.stderr)
        return None
    return {
        "effective_date": snap["effective_date"],
        "rates": rates,
    }


def _reference_usd(parallel):
    """سعر الدولار الكاش (طرابلس) كمرجع، أو None."""
    if not parallel:
        return None
    for rate in parallel["rates"]:
        if rate["key"] == "USD_CASH":
            return rate["value"]
    return None


# ------------------------------------------------------------------ أخبار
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
    """يجلب أخباراً اقتصادية حقيقية من صفحات قوائم تم جلبها فعلاً.
    يعيد قائمة عناصر {title, url, source, published_hint?}."""
    items = []
    seen_urls = set()

    # 1) المشهد — قسم الاقتصاد (عربي)
    try:
        listing = scraper.fetch(scraper.AKHBAR_LIST_URL)
        picked = 0
        for title, url in _akhbar_listing_items(listing):
            if picked >= MAX_AKHBAR_ITEMS:
                break
            if not _is_market_news(title, AR_MARKET_WORDS):
                continue
            if url in seen_urls:
                continue
            seen_urls.add(url)
            item = {"title": title, "url": url, "source": "المشهد"}
            try:
                hint = _akhbar_article_date(scraper.fetch(url))
                if hint:
                    item["published_hint"] = hint
            except Exception:  # noqa: BLE001 - بلا تاريخ أفضل من لا خبر
                pass
            items.append(item)
            picked += 1
        print(f"[news] akhbar: {picked} items")
    except Exception as exc:  # noqa: BLE001
        print(f"[news] akhbar listing FAILED: {exc}", file=sys.stderr)

    # 2) Libya Observer — قسم الاقتصاد (إنجليزي)
    try:
        listing = scraper.fetch(OBSERVR_ECONOMY_URL)
        picked = 0
        for title, url in _observer_listing_items(listing):
            if picked >= MAX_OBSERVER_ITEMS or len(items) >= MAX_NEWS_ITEMS:
                break
            if not _is_market_news(title, EN_MARKET_WORDS):
                continue
            if url in seen_urls:
                continue
            seen_urls.add(url)
            item = {"title": title, "url": url,
                    "source": "Libya Observer"}
            try:
                hint = _observer_article_date(scraper.fetch(url))
                if hint:
                    item["published_hint"] = hint
            except Exception:  # noqa: BLE001
                pass
            items.append(item)
            picked += 1
        print(f"[news] observer: {picked} items")
    except Exception as exc:  # noqa: BLE001
        print(f"[news] observer listing FAILED: {exc}", file=sys.stderr)

    return items[:MAX_NEWS_ITEMS]


# ------------------------------------------------------------------ رئيسي
def main():
    parallel = build_parallel()
    official = build_official()

    n_parallel = len(parallel["rates"]) if parallel else 0
    n_official = len(official["rates"]) if official else 0
    if n_parallel == 0 and n_official == 0:
        print("[latest] FAILED: no rates from any source; "
              "latest.json left untouched", file=sys.stderr)
        return 1

    latest = {"generated_at": scraper.now_iso()}
    if parallel:
        latest["parallel"] = parallel
    if official:
        latest["official"] = official
    ref_usd = _reference_usd(parallel)
    if ref_usd is not None:
        latest["reference_usd"] = ref_usd

    path = scraper.save_cache("latest.json", latest)
    usd_cash = next((r["value"] for r in (parallel or {}).get("rates", [])
                     if r["key"] == "USD_CASH"), None)
    usd_off = next((r["average"] for r in (official or {}).get("rates", [])
                    if r["code"] == "USD"), None)
    print(f"[latest] parallel={n_parallel} official={n_official} -> {path}")
    print(f"    USD cash={usd_cash} official USD avg={usd_off} "
          f"effective={official['effective_date'] if official else '-'}")

    news_items = fetch_news()
    npath = scraper.save_cache("news.json", {"items": news_items})
    print(f"[news] {len(news_items)} items -> {npath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
