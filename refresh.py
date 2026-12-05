#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
refresh.py — يجلب الأسعار من المصدرين ويحفظها في data/
الاستخدام:
    python3 refresh.py
يكتب:
    data/rates.json         (السوق الموازي)
    data/central-bank.json  (نشرة مصرف ليبيا المركزي)
عند فشل مصدر: يطبع الخطأ، ويبقي الملف القديم كما هو (لا أرقام مخترعة).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scraper


def main():
    ok_parallel = ok_official = False
    try:
        parallel = scraper.scrape_parallel()
        path = scraper.save_cache("rates.json", parallel)
        print(f"[parallel] {parallel['count']} rates from "
              f"{parallel['source']} -> {path}")
        for row in parallel["rates"]:
            if row["currency"] == "USD":
                print(f"    {row['description']}: {row['rate']} "
                      f"(observed {row['observed_at']})")
        ok_parallel = True
    except Exception as exc:  # noqa: BLE001
        print(f"[parallel] FAILED: {exc}", file=sys.stderr)

    try:
        official = scraper.scrape_official()
        path = scraper.save_cache("central-bank.json", official)
        usd = next((r for r in official["rates"] if r["currency"] == "USD"),
                   None)
        print(f"[official] {official['count']} rates, effective "
              f"{official['effective_date']} -> {path}")
        if usd:
            print(f"    USD avg {usd['rate']} buy {usd['buy']} "
                  f"sell {usd['sell']}")
        ok_official = True
    except Exception as exc:  # noqa: BLE001
        print(f"[official] FAILED: {exc}", file=sys.stderr)

    if not (ok_parallel and ok_official):
        sys.exit(1)


if __name__ == "__main__":
    main()
