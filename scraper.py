#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dinar Rates API — scrapers (واجهة أسعار الدينار)
المكتبة القياسية فقط (urllib + re) — لا حاجة لأي تثبيت.

المصادر:
  1) الرسمي: مصرف ليبيا المركزي  https://cbl.gov.ly/currency-exchange-rates/
     جدول HTML عام: التاريخ، العملة، الوحدة، المتوسط، بيع، شراء.
  2) الموازي (أساسي): أخبار ليبيا — المشهد، أحدث مقال "السوق الموازي"
     https://www.libyaakhbar.com/business-news/
     فيه: دولار كاش (طرابلس/بنغازي/زليتن)، صكوك حسب المصرف،
     حوالة تركيا/دبي، يورو، باوند، عملات أخرى، ذهب عيار 18 و21، فضة.
  3) الموازي (احتياطي): https://libyandinars.com/souq-al-mushir
     سعر مرجعي عام واحد للدولار، مع وقت الجمع. ليس تسعيرة مؤكدة
     لسوق المشير، ولا يوجد فيه تقسيم كاش/صك/تحويل.

قاعدة ذهبية: لا نخترع أي سعر. كل رقم في المخرجات يأتي من صفحة
تم جلبها فعلاً، مع وقت المشاهدة (observed_at) أو تاريخ النشرة
(effective_date). عند فشل الجلب نحتفظ بآخر قيمة صالحة ونعلّمها stale.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

CBL_URL = "https://cbl.gov.ly/currency-exchange-rates/"
MUSHIR_URL = "https://libyandinars.com/souq-al-mushir"
REFERENCE_URL = "https://libyandinars.com/usd"
AKHBAR_LIST_URL = "https://www.libyaakhbar.com/business-news/"

USER_AGENT = "DinarRatesAPI/1.0 (local clone; educational/personal use)"
TIMEOUT = 30

# خبر أسعار الصرف يعتبر طازجاً إذا كان عمره أقل من 12 ساعة،
# و"مغلقاً" (خارج ساعات السوق) إذا كان أقل من 24 ساعة.
FRESH_HOURS = 12
CLOSED_HOURS = 24

AR_MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "مايو": 5, "يونيو": 6,
    "يوليو": 7, "أغسطس": 8, "سبتمبر": 9, "أكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
}

# أسماء العملات في جدول المركزي -> رمز ISO
CBL_ISO = {
    "الدولار الأمريكي": "USD",
    "اليورو": "EUR",
    "الجنيه الاسترليني": "GBP",
    "الدولار الكندي": "CAD",
    "الدولار الاسترالي": "AUD",
    "الفرنك السويسري": "CHF",
    "الكرونر السويدي": "SEK",
    "الكرونر النرويجي": "NOK",
    "الكرونر الدنمركي": "DKK",
    "الين الياباني": "JPY",
    "الريال السعودي": "SAR",
    "الدرهم الاماراتي": "AED",
    "الدينار التونسي": "TND",
    "الدينار الجزائري": "DZD",
    "الدرهم المغربي": "MAD",
    "اوقية موريتانية": "MRO",
    "فرنك افريقي": "XAF",
    "الروبل الروسي": "RUB",
    "الليرة التركية": "TRY",
    "الايوان الصيني": "CNY",
}

# أسماء العملات العربية في مقالات المشهد -> رمز ISO
AKHBAR_ISO = {
    "الدينار التونسي": "TND",
    "الدينار الأردني": "JOD",
    "الليرة التركية": "TRY",
    "الجنيه المصري": "EGP",
}


def now_iso():
    """الوقت الحالي UTC بصيغة ISO."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tripoli_today():
    """تاريخ اليوم في طرابلس (UTC+2، ليبيا بلا توقيت صيفي)."""
    return datetime.now(timezone(timedelta(hours=2))).date()


def fetch(url):
    """يجلب صفحة ويعيد نصها. يرفع استثناء عند الفشل."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        raw = resp.read()
    return raw.decode("utf-8", errors="replace")


def _num(text):
    """يستخرج أول عدد من نص مثل '6.509 د.ل'."""
    m = re.search(r"[\d]+(?:\.[\d]+)?", text or "")
    return float(m.group(0)) if m else None


def _f4(value):
    """ينسّق عدداً بأربع خانات عشرية كنص (مثل مواصفات Dinar API)."""
    return f"{value:.4f}"


def _parse_iso_datetime(value):
    """يحول نص ISO إلى datetime (aware). يعيد None عند الفشل."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _age_hours(observed_at):
    """عمر المشاهدة بالساعات. None إذا تعذّر التحليل."""
    dt = _parse_iso_datetime(observed_at)
    if dt is None:
        return None
    return (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0


def _freshness(observed_at):
    """fresh / closed / stale حسب عمر أحدث مشاهدة."""
    age = _age_hours(observed_at)
    if age is None:
        return "stale"
    if age < FRESH_HOURS:
        return "fresh"
    if age < CLOSED_HOURS:
        return "closed"
    return "stale"


def _is_fresh(observed_at):
    return _freshness(observed_at) == "fresh"


def _rate_row(base, currency, market_ar, description, rate, market_type,
              observed_at, unit_size=1):
    """يبني صف سعر واحد بنفس شكل مواصفات Dinar API."""
    rate = float(rate)
    return {
        "base": base,
        "quote": "LYD",
        "currency": currency,
        "market": market_ar,
        "description": description,
        "rate": _f4(rate),
        "per_lyd": _f4(1.0 / rate) if rate else None,
        "observed_at": observed_at,
        "market_type": market_type,
        "fresh": _is_fresh(observed_at),
        "rate_basis": "single_unit",
        "unit_size": unit_size,
    }


# ---------------------------------------------------------------- الرسمي
def parse_cbl(html):
    """يحلّل جدول مصرف ليبيا المركزي ويعيد لقطة رسمية كاملة."""
    tables = re.findall(r"<table.*?</table>", html, re.S | re.I)
    if not tables:
        raise ValueError("CBL: no table found")
    rows = re.findall(r"<tr.*?</tr>", tables[0], re.S | re.I)
    rates = []
    effective_date = None
    skipped = []
    for row in rows:
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)
        cells = [re.sub(r"<[^>]+>", "", c).replace("\xa0", " ").strip()
                 for c in cells]
        if len(cells) < 6:
            continue
        # صف العنوان: التاريخ | العملة | الوحدة | المتوسط | بيع | شراء
        # (مطابقة تامة — لأن خلايا البيانات تبدأ بنفس التسميات مع نقطتين)
        if cells[0].strip() == "التاريخ" and cells[1].strip() == "العملة":
            continue
        date = cells[0].split(":", 1)[-1].strip()
        name = cells[1].split(":", 1)[-1].strip()
        unit_raw = re.sub(r"\s+", " ", cells[2].split(":", 1)[-1].strip())
        avg = _num(cells[3])
        sell = _num(cells[4])   # "بيع" في جدول المركزي
        buy = _num(cells[5])    # "شراء" في جدول المركزي
        if effective_date is None:
            effective_date = date
        code = CBL_ISO.get(name)
        if code is None or avg is None or sell is None or buy is None:
            skipped.append(name)
            continue
        m = re.search(r"(\d+)", unit_raw)
        unit_size = int(m.group(1)) if m else 1
        rate = avg / unit_size
        rates.append({
            "currency": code,
            "base": code,
            "quote": "LYD",
            "description": name,
            "market_type": "official",
            "effective_date": date,
            "unit": unit_raw,
            "unit_size": unit_size,
            "rate": _f4(rate),
            "buy": _f4(buy / unit_size),
            "sell": _f4(sell / unit_size),
            "inverse_rate": _f4(1.0 / rate),
            "per_lyd": _f4(1.0 / rate),
            "published": {
                "average": _f4(avg),
                "buy": _f4(buy),
                "sell": _f4(sell),
            },
        })
    if not rates or not effective_date:
        raise ValueError("CBL: empty table")
    notes = []
    if skipped:
        notes.append("عملات لم تُطابق رمز ISO فأُهملت: " + "، ".join(skipped))
    return {
        "source": "Central Bank of Libya",
        "source_url": CBL_URL,
        "last_sync_at": now_iso(),
        "effective_date": effective_date,
        "stale": False,
        "count": len(rates),
        "rates": rates,
        "notes": notes,
    }


def scrape_official():
    """يجلب نشرة المركزي الرسمية."""
    return parse_cbl(fetch(CBL_URL))


# ------------------------------------------------------- الموازي: المشهد
def _clean_text(html):
    """ينزع الوسوم والسكربتات من HTML ويعيد نصاً عادياً."""
    text = re.sub(r"<script.*?</script>", "", html, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", "", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text)


def find_latest_price_article(listing_html):
    """من صفحة قائمة اقتصاد أخبار ليبيا: أحدث مقال أسعار سوق موازي.
    نختار أول مقال عنوانه فيه 'السوق الموازي' و'أسعار' (وليس مقال رأي)."""
    items = re.findall(
        r'<li class="post-item([^"]*)">.*?<a aria-label="([^"]+)" '
        r'href="(https://www\.libyaakhbar\.com/business-news/\d+\.html)"',
        listing_html, re.S)
    for _cls, title, url in items:
        if "السوق الموازي" in title and ("أسعار" in title or "سعر" in title):
            return url, title
    return None, None


def _arabic_date_to_iso(text):
    """'4 ديسمبر 2026' -> '2026-12-04T12:00:00+02:00' (ظهراً بتوقيت ليبيا)."""
    m = re.search(
        r"(\d{1,2})\s+(يناير|فبراير|مارس|أبريل|مايو|يونيو|يوليو|أغسطس|"
        r"سبتمبر|أكتوبر|نوفمبر|ديسمبر)\s+(\d{4})", text)
    if not m:
        return None
    day, month_ar, year = int(m.group(1)), m.group(2), int(m.group(3))
    return (f"{year:04d}-{AR_MONTHS[month_ar]:02d}-{day:02d}"
            "T12:00:00+02:00")


def parse_akhbar_article(html, url):
    """يحلّل مقال أسعار المشهد ويعيد لقطة موازية كاملة."""
    text = _clean_text(html)
    m = re.search(r'datePublished"\s*:\s*"([^"]+)"', html)
    observed_at = m.group(1) if m else _arabic_date_to_iso(text)
    if not observed_at:
        raise ValueError("akhbar: no publish date found")

    rates = []

    def add_cash(pattern, base, currency, description):
        mm = re.search(pattern, text)
        if mm:
            rates.append(_rate_row(base, currency, "نقدي", description,
                                   float(mm.group(1)), "cash", observed_at))

    # دولار كاش حسب المدينة
    add_cash(r"سجل في طرابلس.*?إلى\s+(\d+\.\d+)\s*دينار",
             "USD", "USD", "دولار أمريكي — كاش طرابلس")
    add_cash(r"في مدينة بنغازي\s+(\d+\.\d+)\s*دينار",
             "USD", "USD", "دولار أمريكي — كاش بنغازي")
    add_cash(r"في زليتن\s+(\d+\.\d+)\s*دينار",
             "USD", "USD", "دولار أمريكي — كاش زليتن")
    # يورو وباوند كاش
    add_cash(r"اليورو[^0-9]{0,40}?(\d+\.\d+)\s*دينار",
             "EUR", "EUR", "يورو — كاش")
    add_cash(r"الجنيه الإسترليني[^0-9]{0,50}?(\d+\.\d+)\s*د",
             "GBP", "GBP", "جنيه إسترليني — كاش")
    # عملات أخرى كاش
    for name_ar, code in AKHBAR_ISO.items():
        mm = re.search(re.escape(name_ar) + r":\s*(\d+\.\d+)", text)
        if mm:
            rates.append(_rate_row(code, code, "نقدي",
                                   f"{name_ar} — كاش",
                                   float(mm.group(1)), "cash", observed_at))

    # حوالات: تركيا ودبي
    for dest in ("تركيا", "دبي"):
        mm = re.search(r"الحوالة إلى " + dest + r"\s+(\d+\.\d+)", text)
        if mm:
            rates.append(_rate_row(
                "USD", "USD", "تحويل",
                f"دولار أمريكي — حوالة إلى {dest}",
                float(mm.group(1)), "transfer", observed_at))

    # صكوك: فقرة الصكوك فقط، مصرفاً مصرفاً
    sec = text
    i = text.find("عبر الصكوك المصرفية")
    if i >= 0:
        j = text.find("ويرى خبراء", i)
        sec = text[i:j if j > i else len(text)]
    seen_banks = set()
    for bank, price in re.findall(
            r"((?:ال)?مصرف\s+[^:]{2,40}?):\s*(\d+\.\d+)\s*دينار", sec):
        bank = bank.strip()
        if bank in seen_banks:
            continue
        seen_banks.add(bank)
        rates.append(_rate_row("USD", "USD", "صك مصرفي",
                               f"دولار أمريكي — صك {bank}",
                               float(price), "bank_cheque", observed_at))

    if not rates:
        raise ValueError("akhbar: no prices parsed from article")

    # معادن (خارج جدول العملات — وحدة الغرام)
    metals = {"unit": "LYD/gram", "observed_at": observed_at}
    m18 = re.search(r"عيار 18\)\s*(\d+)\s*دينار", text)
    m21 = re.search(r"عيار 21\):\s*(\d+)", text)
    mint = re.search(r"الذهب المسبوك:\s*(\d+)", text)
    silv = re.search(r"مسبوك الفضة التركية:\s*(\d+\.\d+)", text)
    if m18:
        metals["gold_18k_per_gram"] = int(m18.group(1))
    if m21:
        metals["gold_21k_per_gram"] = int(m21.group(1))
    if mint:
        metals["gold_mint_per_gram"] = int(mint.group(1))
    if silv:
        metals["silver_turkish_per_gram"] = float(silv.group(1))

    snap = {
        "source": "libyaakhbar.com (المشهد)",
        "source_url": url,
        "mode": "news_article",
        "last_sync_at": now_iso(),
        "count": len(rates),
        "with_price": len(rates),
        "rates": rates,
        "freshness_status": _freshness(observed_at),
        "stale": _freshness(observed_at) == "stale",
        "collection_method": "public_page",
        "collection_origin": "local_scraper",
        "notes": [
            "أسعار استرشادية من تحديث صحفي يومي، وليست تسعيرة رسمية "
            "لسوق المشير. كل سعر مرفق بوقت نشره.",
        ],
    }
    snap["fresh_count"] = sum(1 for r in rates if r["fresh"])
    if len(metals) > 2:
        snap["metals"] = metals
    return snap


PRIMARY_SOURCE = "libyaakhbar.com (المشهد - سوق طرابلس)"
REFERENCE_SOURCE = "libyandinars.com (مرجع عام - غير مؤكد)"

# قاعدة التأكيد للموازي: لا يُنشر سعر متغيّر إلا إذا اتفق المصدران
# خلال 0.05. فوق 0.15 يُعلَّم "unconfirmed". بينهما "pending".
# في كل الحالات غير المؤكدة نُبقي آخر قيمة صالحة ونعلّمها stale.
CONFIRM_TOLERANCE = 0.05
REJECT_TOLERANCE = 0.15

# حقول زمنية أو مشتقة من الوقت: لا تُعدّ "تغيّراً في القيم".
# لذلك لا يُكتب الملف (ولا يُحدَّث في git) إلا عند تغيّر قيمة فعلية.
# تفاصيل فحص المصدرين (فرق، أسباب) لا تُعدّ تغيّراً وحدها؛ تغيّر الحالة يُعدّ.
SIGNATURE_EXCLUDE = {"last_sync_at", "checked_at", "generated_at",
                     "fetched_at", "observed_at", "fresh",
                     "confirmation", "parallel_check"}


def error_code(exc):
    """رمز قصير لسبب الفشل بلا نص خام ولا روابط."""
    if isinstance(exc, urllib.error.HTTPError):
        return "http_%d" % exc.code
    if isinstance(exc, (urllib.error.URLError, OSError)):
        return "network"
    return "parse"


def _signature(obj):
    if isinstance(obj, dict):
        return {k: _signature(v) for k, v in obj.items()
                if k not in SIGNATURE_EXCLUDE}
    if isinstance(obj, list):
        return [_signature(v) for v in obj]
    return obj


def save_if_changed(name, data):
    """يكتب الملف فقط إذا تغيّرت القيم (وليس الأوقات). يعيد True عند الكتابة."""
    old = load_cache(name)
    if old is not None and _signature(old) == _signature(data):
        return False
    save_cache(name, data)
    return True


# ------------------------------------------------------ الموازي: المشهد
def scrape_akhbar_parallel():
    """المصدر الأساسي: أحدث مقال أسعار سوق موازي من المشهد."""
    listing = fetch(AKHBAR_LIST_URL)
    url, title = find_latest_price_article(listing)
    if not url:
        raise ValueError("akhbar: no price article in listing")
    snap = parse_akhbar_article(fetch(url), url)
    for row in snap["rates"]:
        row["source"] = PRIMARY_SOURCE
        row["url"] = url
    snap["article_title"] = title
    return snap


def tripoli_usd_cash(rows):
    """سعر الدولار الكاش في طرابلس من صفوف السعر، أو None."""
    for row in rows or []:
        if (row.get("currency") == "USD" and row.get("market_type") == "cash"
                and "طرابلس" in (row.get("description") or "")):
            try:
                return float(row["rate"])
            except (KeyError, TypeError, ValueError):
                return None
    return None


# ------------------------------------------- المرجع: libyandinars (غير مؤكد)
def parse_reference(html, url=REFERENCE_URL):
    """سعر مرجعي عام للدولار مع وقت جمعه. لا يُنشر وحده أبداً."""
    m = re.search(
        r'ld-parallel-strip__price[^>]*>\s*([\d.]+)\s*<span>LYD</span>', html)
    if not m:
        m = re.search(r'id="seo-price">\s*([\d.]+)\s*د\.ل', html)
    if not m:
        raise ValueError("reference: price not found")
    t = re.search(r'<time datetime="([^"]+)"', html)
    if not t:
        raise ValueError("reference: no time found")
    return {"source": REFERENCE_SOURCE, "url": url,
            "rate": float(m.group(1)), "observed_at": t.group(1)}


def fetch_reference():
    return parse_reference(fetch(REFERENCE_URL), REFERENCE_URL)


def _official_usd_average(official):
    for r in (official or {}).get("rates", []):
        if r.get("currency") == "USD":
            try:
                return float(r["rate"])
            except (KeyError, TypeError, ValueError):
                return None
    return None


# ------------------------------------------------------- تحديث الموازي
def refresh_parallel(official_usd):
    """يجلب المصدرين ويقرر النشر. يعيد (تقرير، تغيّر_الملف)."""
    store = load_cache("rates.json") or {}
    last_rows = [dict(r) for r in store.get("rates", [])]
    last_val = tripoli_usd_cash(last_rows)
    checked = now_iso()

    confirmation = {
        "primary": {"source": PRIMARY_SOURCE, "ok": False, "error": None,
                    "rate": None, "observed_at": None},
        "reference": {"source": REFERENCE_SOURCE, "url": REFERENCE_URL,
                      "ok": False, "error": None, "rate": None,
                      "observed_at": None},
        "tolerance": CONFIRM_TOLERANCE,
        "reject_above": REJECT_TOLERANCE,
        "difference": None,
        "reasons": [],
    }

    primary = None
    p_val = None
    try:
        primary = scrape_akhbar_parallel()
        p_val = tripoli_usd_cash(primary["rates"])
        if p_val is None:
            raise ValueError("no Tripoli cash price")
        confirmation["primary"].update(
            ok=True, rate=p_val,
            observed_at=primary["rates"][0].get("observed_at"))
    except Exception as exc:  # noqa: BLE001 - نسجل السبب ونبقي القيمة
        primary = None
        confirmation["primary"]["error"] = error_code(exc)
        print(f"[parallel] primary failed: {confirmation['primary']['error']}",
              file=sys.stderr)

    reference = None
    try:
        reference = fetch_reference()
        confirmation["reference"].update(
            ok=True, rate=reference["rate"],
            observed_at=reference["observed_at"])
    except Exception as exc:  # noqa: BLE001
        confirmation["reference"]["error"] = error_code(exc)
        print(f"[parallel] reference failed: "
              f"{confirmation['reference']['error']}", file=sys.stderr)

    publish = False
    if primary is None or reference is None:
        status = "stale"
        confirmation["reasons"].append(
            "مصدر غير متاح، نعرض آخر قيمة صالحة ونعلّمها متأخرة")
    else:
        diff = abs(p_val - reference["rate"])
        confirmation["difference"] = round(diff, 4)
        if official_usd is not None and p_val <= official_usd:
            status = "unconfirmed"
            confirmation["reasons"].append("الموازي ليس أعلى من الرسمي")
        elif diff > REJECT_TOLERANCE:
            status = "unconfirmed"
            confirmation["reasons"].append(
                "الفرق بين المصدرين أكثر من 0.15")
        elif diff > CONFIRM_TOLERANCE:
            status = "pending"
            confirmation["reasons"].append(
                "الفرق بين المصدرين أكثر من 0.05")
        else:
            status = "confirmed"
            publish = last_val is None or abs(p_val - last_val) >= 1e-9

    if publish:
        rows = [dict(r) for r in primary["rates"]]
        metals = primary.get("metals")
        source, source_url = PRIMARY_SOURCE, primary["source_url"]
        article_title = primary.get("article_title")
        last_sync = checked
    else:
        rows = last_rows
        metals = store.get("metals")
        source = store.get("source") or PRIMARY_SOURCE
        source_url = store.get("source_url")
        article_title = store.get("article_title")
        last_sync = checked if status == "confirmed" else store.get("last_sync_at")

    for row in rows:
        row.setdefault("source", source)
        row.setdefault("url", source_url)
        row["status"] = status
        row["stale"] = status != "confirmed"
        row["fresh"] = _is_fresh(row.get("observed_at"))

    new = {
        "source": source,
        "source_url": source_url,
        "article_title": article_title,
        "mode": "news_article",
        "status": status,
        "stale": status != "confirmed",
        "last_sync_at": last_sync,
        "checked_at": checked,
        "count": len(rows),
        "with_price": len(rows),
        "fresh_count": sum(1 for r in rows if r["fresh"]),
        "rates": rows,
        "metals": metals,
        "confirmation": confirmation,
        "notes": [
            "المصدر الأساسي سوق طرابلس (المشير). السعر لا يُنشر إلا إذا "
            "اتفق المصدران خلال 0.05. عند تعذّر المصدر نعرض آخر قيمة صالحة "
            "ونعلّمها متأخرة.",
            "أسعار استرشادية وليست عرض بيع أو شراء. كل سعر مرفق بوقت نشره.",
        ],
    }
    changed = save_if_changed("rates.json", new)
    return new, changed


# ------------------------------------------------------- تحديث الرسمي
def refresh_official():
    """نشرة المركزي. عند الفشل نبقي آخر نشرة ونعلّمها stale."""
    old = load_cache("central-bank.json")
    try:
        snap = scrape_official()
        changed = save_if_changed("central-bank.json", snap)
        return snap, changed, {"ok": True, "error": None}
    except Exception as exc:  # noqa: BLE001
        code = error_code(exc)
        print(f"[official] FAILED: {code}", file=sys.stderr)
        if old is None:
            return None, False, {"ok": False, "error": code}
        old = dict(old)
        old["stale"] = True
        changed = save_if_changed("central-bank.json", old)
        return old, changed, {"ok": False, "error": code}


def refresh_all():
    """يجلب الرسمي ثم الموازي (لمقارنة الموازي بالرسمي). يعيد تقريراً."""
    official, off_changed, off_status = refresh_official()
    parallel, par_changed = refresh_parallel(_official_usd_average(official))
    return {
        "official": official, "official_changed": off_changed,
        "official_status": off_status,
        "parallel": parallel, "parallel_changed": par_changed,
    }


# ------------------------------------------------------------- التخزين
def load_cache(name):
    """يقرأ ملف cache من data/ ويعيد dict أو None."""
    path = os.path.join(DATA_DIR, name)
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def save_cache(name, data):
    """يكتب dict إلى data/ بصيغة JSON مقروءة."""
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return path
