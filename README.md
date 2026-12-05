# أسعار الدينار الليبي

مستودع يجمع أسعار الدينار الليبي (السوق الموازي ونشرة مصرف ليبيا المركزي) ويحدّثها تلقائياً كل 30 دقيقة عبر GitHub Actions.

## الروابط العامة للبيانات

الشاشة تقرأ ملف `latest.json` من هذا الرابط:

- الشاشة الحية: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/latest.json
- السوق الموازي: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/rates.json
- نشرة مصرف ليبيا المركزي: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/central-bank.json
- الأخبار: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/news.json

## الملفات

| الملف | وظيفته |
| --- | --- |
| `data/latest.json` | الأسعار بالصيغة التي تقرأها الشاشة (موازي + رسمي) |
| `data/rates.json` | أسعار السوق الموازي كما جُمعت من المصدر |
| `data/central-bank.json` | نشرة مصرف ليبيا المركزي لأسعار الصرف |
| `data/news.json` | أخبار اقتصادية مؤثرة في السوق مع روابطها الأصلية |
| `scraper.py` | يجلب الأسعار من المصدرين ويحفظها في مجلد `data/` |
| `refresh.py` | يشغّل الجلب ويحفظ `rates.json` و`central-bank.json` |
| `make_latest.py` | يبني `latest.json` و`news.json` من المصادر، أو من آخر بيانات محفوظة عند تعذّر المصدر |
| `server.py` | خادم محلي اختياري يعرض نفس البيانات عبر واجهة HTTP |
| `openapi.json` | توثيق واجهة `server.py` (للقراءة فقط) |
| `.github/workflows/refresh.yml` | المهمة التلقائية "Refresh rates" التي تعمل كل 30 دقيقة وتحفظ البيانات الجديدة |

## التشغيل محلياً

```
python3 refresh.py && python3 make_latest.py
python3 server.py
```

عند فشل مصدر، يبقى الملف القديم كما هو ولا تُضاف أرقام جديدة.
