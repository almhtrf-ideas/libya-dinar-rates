#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
refresh.py — يجلب الأسعار من المصدرين ويحدّث data/
الاستخدام:
    python3 refresh.py
يكتب (فقط عند تغيّر قيمة فعلية):
    data/rates.json         (السوق الموازي + حالة التأكيد)
    data/central-bank.json  (نشرة مصرف ليبيا المركزي)
قواعد:
- الموازي يُنشر فقط إذا اتفق المصدر الأساسي والمرجع خلال 0.05.
- عند فشل مصدر (أو رفضه للطلب 403) نُبقي آخر قيمة صالحة ونعلّمها stale.
  لا نتجاوز أي حجب، ولا نعيد المحاولة بسرعة.
- الخروج برمز 0 عند فشل مصدر معالج (الحالة تُسجَّل في الملف)،
  ورمز 1 فقط عند عطل برمجي غير متوقع.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scraper


def main():
    report = scraper.refresh_all()

    off = report["official"]
    off_status = report["official_status"]
    if off:
        usd = next((r for r in off["rates"] if r["currency"] == "USD"), None)
        print(f"[official] {off['count']} rates, effective "
              f"{off['effective_date']} changed={report['official_changed']}"
              f" ok={off_status['ok']}")
        if usd:
            print(f"    USD avg {usd['rate']} buy {usd['buy']} "
                  f"sell {usd['sell']}")
    else:
        print(f"[official] no data (error={off_status['error']})")

    par = report["parallel"]
    print(f"[parallel] status={par['status']} rows={par['count']} "
          f"changed={report['parallel_changed']}")
    conf = par["confirmation"]
    print(f"    primary ok={conf['primary']['ok']} "
          f"error={conf['primary']['error']}; reference "
          f"ok={conf['reference']['ok']} error={conf['reference']['error']}"
          f"; difference={conf['difference']}")
    for reason in conf["reasons"]:
        print(f"    reason: {reason}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - عطل برمجي فقط
        print(f"[refresh] crash: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
