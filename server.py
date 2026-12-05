#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Dinar Rates API — server (واجهة أسعار الدينار)
المكتبة القياسية فقط (http.server + json). بلا اشتراك وبلا مفاتيح.

التشغيل:
    python3 refresh.py        # أول مرة: يجلب الأسعار ويحفظها في data/
    python3 server.py         # يشتغل على http://127.0.0.1:8000
    python3 server.py --port 9000 --host 0.0.0.0   # منفذ/واجهة أخرى

النقاط:
    GET /                     صفحة عربية صغيرة تعرض الأسعار الحالية
    GET /api/rates            السوق الموازي (افتراضياً كل الصفوف)
    GET /api/rates?market_type=cash | transfer | bank_cheque | all
                              (all = الموازي + الرسمي معاً)
    GET /api/central-bank    نشرة مصرف ليبيا المركزي الرسمية
    GET /health              حالة المُغذّيات (عام، بلا مصادقة)
    GET /coverage            كتالوج الأدوات بلا أسعار (عام، بلا مصادقة)
    GET /openapi.json        توثيق OpenAPI لهذه الواجهة

الخادم يقرأ من ملفات data/، وإذا مرّت أكثر من 30 دقيقة على آخر
جلب يعيد الجلب تلقائياً. عند فشل الجلب يقدّم آخر قيمة محفوظة
مع وسم stale، ولا يخترع أي رقم أبداً.
"""

import argparse
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import scraper

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REFRESH_AFTER_SECONDS = 30 * 60  # أعد الجلب إذا مرّت 30 دقيقة

_lock = threading.Lock()
_last_refresh_attempt = 0.0


# ------------------------------------------------------------ المساعدة
def _utc_now():
    return datetime.now(timezone.utc)


def _iso_now():
    return _utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")


def _tripoli_today():
    return datetime.now(timezone(timedelta(hours=2))).date()


def _parse_dt(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _age_seconds(iso):
    dt = _parse_dt(iso)
    if dt is None:
        return None
    return (_utc_now() - dt).total_seconds()


def _cache_age(name):
    path = os.path.join(scraper.DATA_DIR, name)
    try:
        return time.time() - os.path.getmtime(path)
    except OSError:
        return None


def _maybe_refresh():
    """يعيد الجلب إذا كان الكاش قديماً أو مفقوداً (مرة كل 30 دقيقة كحد أقصى
    للمحاولات). عند الفشل يبقي الكاش القديم كما هو."""
    global _last_refresh_attempt
    with _lock:
        now = time.time()
        ages = [_cache_age("rates.json"), _cache_age("central-bank.json")]
        oldest = max(a for a in ages if a is not None) if any(
            a is not None for a in ages) else None
        if oldest is not None and oldest < REFRESH_AFTER_SECONDS:
            return
        if now - _last_refresh_attempt < REFRESH_AFTER_SECONDS:
            return
        _last_refresh_attempt = now
        try:
            par, off = scraper.scrape_all()
            scraper.save_cache("rates.json", par)
            scraper.save_cache("central-bank.json", off)
        except Exception:
            pass  # يبقى الكاش القديم؛ تُعلَّم الحالة stale في الردود


def _load(name):
    return scraper.load_cache(name)


def _parallel_status(snap):
    """fresh / closed / stale / unavailable للموازي (حسب أحدث مشاهدة)."""
    if not snap or not snap.get("rates"):
        return "unavailable"
    observed = [r.get("observed_at") for r in snap["rates"]
                if r.get("observed_at")]
    ages = [_age_seconds(o) for o in observed]
    ages = [a for a in ages if a is not None]
    if not ages:
        return "unavailable"
    newest = min(ages)
    if newest < 12 * 3600:
        return "fresh"
    if newest < 24 * 3600:
        return "closed"
    return "stale"


def _official_status(snap):
    """fresh إذا كانت النشرة بتاريخ اليوم أو خلال اليومين السابقين
    (يغطي عطلة نهاية الأسبوع)، stale إذا أقدم، unavailable إذا لا بيانات."""
    if not snap or not snap.get("rates"):
        return "unavailable"
    try:
        eff = datetime.strptime(
            snap["effective_date"], "%Y-%m-%d").date()
    except (KeyError, ValueError):
        return "unavailable"
    days = (_tripoli_today() - eff).days
    if 0 <= days <= 2:
        return "fresh"
    return "stale"


def _fresh_count(snap):
    if not snap:
        return 0
    return sum(1 for r in snap.get("rates", []) if r.get("fresh"))


# ------------------------------------------------------------- الردود
def _parallel_view(snap, market_type=None):
    """لقطة الموازي، مع فلترة اختيارية حسب market_type."""
    if not snap:
        return None
    view = dict(snap)
    rates = list(snap.get("rates", []))
    if market_type:
        rates = [r for r in rates if r.get("market_type") == market_type]
        view.pop("metals", None)
    view["rates"] = rates
    view["count"] = len(rates)
    view["with_price"] = len(rates)
    view["fresh_count"] = sum(1 for r in rates if r.get("fresh"))
    status = _parallel_status(snap)
    view["freshness_status"] = status
    view["stale"] = status in ("stale", "unavailable")
    return view


def _health():
    """يبني رد /health حسب دليل الربط."""
    _maybe_refresh()
    par = _load("rates.json")
    off = _load("central-bank.json")
    p_status = _parallel_status(par)
    o_status = _official_status(off)
    eff = (off or {}).get("effective_date")
    older = None
    if eff:
        try:
            older = (datetime.strptime(eff, "%Y-%m-%d").date()
                     < _tripoli_today())
        except ValueError:
            older = None
    ok = p_status in ("fresh", "closed") and o_status == "fresh"
    body = {
        "status": "ok" if ok else "degraded",
        "checked_at": _iso_now(),
        "max_age_seconds": None,
        "feeds": {
            "parallel": {
                "status": p_status,
                "last_sync_at": (par or {}).get("last_sync_at"),
                "count": len((par or {}).get("rates", [])),
                "fresh_count": _fresh_count(par),
                "collection_origin": "local_scraper",
            },
            "official": {
                "status": o_status,
                "last_sync_at": (off or {}).get("last_sync_at"),
                "effective_date": eff,
                "older_bulletin": older,
                "count": len((off or {}).get("rates", [])),
            },
        },
    }
    return (200 if ok else 503), body


def _coverage():
    """يبني رد /coverage: كتالوج الأدوات بلا أسعار."""
    _maybe_refresh()
    par = _load("rates.json")
    off = _load("central-bank.json")

    def groups(snap):
        out = {}
        for r in (snap or {}).get("rates", []):
            key = r.get("market_type", "unknown")
            out.setdefault(key, []).append({
                "description": r.get("description"),
                "currency": r.get("currency"),
                "base": r.get("base"),
                "quote": r.get("quote"),
            })
        return out

    parallel = None
    if par and par.get("rates"):
        g = groups(par)
        parallel = {"count": sum(len(v) for v in g.values()), "groups": g}
    official = None
    if off and off.get("rates"):
        g = groups(off)
        official = {"count": sum(len(v) for v in g.values()), "groups": g}
    if parallel is None and official is None:
        return 503, {"error": "coverage_unavailable"}
    return 200, {"parallel": parallel, "official": official}


# ----------------------------------------------------------- الصفحة /
def _home_html():
    _maybe_refresh()
    par = _load("rates.json") or {}
    off = _load("central-bank.json") or {}

    def row(r):
        return (f"<tr><td>{r.get('description', '')}</td>"
                f"<td>{r.get('rate', '')}</td>"
                f"<td>{(r.get('observed_at') or '')[:16].replace('T', ' ')}</td>"
                f"</tr>")

    def off_row(r):
        return (f"<tr><td>{r.get('description', '')}</td>"
                f"<td>{r.get('rate', '')}</td>"
                f"<td>{r.get('effective_date', '')}</td>"
                f"</tr>")

    off_rows = "".join(off_row(r) for r in off.get("rates", [])
                      if r.get("currency") in ("USD", "EUR", "GBP"))
    par_rows = "".join(row(r) for r in par.get("rates", []))
    metals = par.get("metals") or {}
    metal_rows = ""
    metal_time = (metals.get("observed_at") or "")[:16].replace("T", " ")
    for key, label in (("gold_18k_per_gram", "ذهب عيار 18 (للغرام)"),
                       ("gold_21k_per_gram", "ذهب عيار 21 (للغرام)"),
                       ("silver_turkish_per_gram", "فضة تركية (للغرام)")):
        if key in metals:
            metal_rows += (f"<tr><td>{label}</td><td>{metals[key]}</td>"
                           f"<td>{metal_time}</td></tr>")
    usd_off = next((r for r in off.get("rates", [])
                    if r.get("currency") == "USD"), None)
    usd_cash = next((r for r in par.get("rates", [])
                     if r.get("currency") == "USD"
                     and r.get("market_type") == "cash"), None)
    gap = ""
    if usd_off and usd_cash:
        try:
            g = (float(usd_cash["rate"]) / float(usd_off["rate"]) - 1) * 100
            gap = (f"<p>الفجوة بين الموازي (كاش) والرسمي: "
                   f"<b>{g:.1f}%</b></p>")
        except (ValueError, ZeroDivisionError):
            pass
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>أسعار الدينار الليبي</title>
<style>body{{font-family:sans-serif;max-width:760px;margin:2em auto;
padding:0 1em;line-height:1.7}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ccc;padding:6px 10px;text-align:right}}
th{{background:#f0f0f0}}.muted{{color:#666;font-size:.9em}}</style></head>
<body><h1>أسعار الدينار الليبي</h1>
{gap}
<h2>السوق الموازي — {par.get('source', '—')}</h2>
<p class="muted">آخر تحديث: {par.get('last_sync_at', '—')} —
<a href="{par.get('source_url', '#')}">المصدر</a></p>
<table><tr><th>البيان</th><th>السعر (د.ل)</th><th>وقت المشاهدة</th></tr>
{par_rows}{metal_rows}</table>
<h2>الرسمي — مصرف ليبيا المركزي</h2>
<p class="muted">تاريخ النشرة: {off.get('effective_date', '—')} —
<a href="{off.get('source_url', '#')}">المصدر</a></p>
<table><tr><th>العملة</th><th>المتوسط (د.ل)</th><th>تاريخ النشرة</th></tr>
{off_rows}</table>
<p class="muted">أسعار الموازي استرشادية من تحديثات صحفية عامة وليست تسعيرة
رسمية لسوق المشير. كامل البيانات: <a href="/api/rates">/api/rates</a> و
<a href="/api/central-bank">/api/central-bank</a> —
التوثيق: <a href="/openapi.json">/openapi.json</a></p>
</body></html>"""


# ------------------------------------------------------------ الخادم
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # سجل هادئ
        pass

    def _send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status, html):
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if path == "/":
            self._send_html(200, _home_html())
            return
        if path == "/openapi.json":
            fpath = os.path.join(BASE_DIR, "openapi.json")
            try:
                with open(fpath, encoding="utf-8") as fh:
                    self._send_json(200, json.load(fh))
            except OSError:
                self._send_json(500, {"error": "openapi_unavailable"})
            return
        if path == "/health":
            status, body = _health()
            self._send_json(status, body)
            return
        if path == "/coverage":
            status, body = _coverage()
            self._send_json(status, body)
            return

        _maybe_refresh()
        if path == "/api/rates":
            mtypes = query.get("market_type", [None])[0]
            if mtypes not in (None, "cash", "transfer", "bank_cheque",
                             "all"):
                self._send_json(400, {"error": "unsupported_market_type"})
                return
            par = _load("rates.json")
            off = _load("central-bank.json")
            if mtypes == "all":
                if not par and not off:
                    self._send_json(503, {"error": "waiting_for_feed"})
                    return
                self._send_json(200, {
                    "markets": {
                        "parallel": _parallel_view(par),
                        "official": off,
                    }})
                return
            if not par:
                self._send_json(503, {"error": "waiting_for_feed"})
                return
            self._send_json(200, _parallel_view(par, mtypes))
            return
        if path == "/api/central-bank":
            off = _load("central-bank.json")
            if not off:
                self._send_json(503, {"error": "waiting_for_feed"})
                return
            self._send_json(200, off)
            return
        self._send_json(404, {"error": "not_found"})


def main():
    parser = argparse.ArgumentParser(description="Dinar Rates API server")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Dinar Rates API on http://{args.host}:{args.port}  "
          f"(Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
