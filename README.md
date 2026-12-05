# أسعار الدينار الليبي

مستودع يجمع أسعار الدينار الليبي (السوق الموازي ونشرة مصرف ليبيا المركزي) ويحدّثها تلقائياً كل 30 دقيقة عبر GitHub Actions. يُحفظ الملف في المستودع فقط عند تغيّر قيمة فعلية، لذلك لا تظهر في السجل تحديثات فارغة.

## الروابط العامة للبيانات

الشاشة تقرأ ملف `latest.json` من هذا الرابط:

- الشاشة الحية: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/latest.json
- السوق الموازي: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/rates.json
- نشرة مصرف ليبيا المركزي: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/central-bank.json
- الأخبار: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/news.json
- سجل القيم: https://raw.githubusercontent.com/almhtrf-ideas/libya-dinar-rates/main/data/history.jsonl

## الملفات

| الملف | وظيفته |
| --- | --- |
| `data/latest.json` | الأسعار بالصيغة التي تقرأها الشاشة (موازي + رسمي) مع قسم `health` (عدد الأسعار، المصادر، وقت التوليد، علم التأخير) |
| `data/rates.json` | السوق الموازي: كل سعر مع `observed_at` و`source` و`url` و`status`، ومعلومات فحص المصدرين في `confirmation` |
| `data/central-bank.json` | نشرة مصرف ليبيا المركزي لأسعار الصرف مع `effective_date` |
| `data/news.json` | حتى 12 خبراً (عنوان، رابط، مصدر، تاريخ)، ومعه علم إذا لم يكن هناك خبر أحدث من 24 ساعة |
| `data/history.jsonl` | سطر JSON واحد عند تغيّر قيمة فعلية في تحديث ناجح (التاريخ، دولار الكاش الموازي، الرسمي، اليورو، الذهب) |
| `scraper.py` | يجلب المصادر ويطبّق قواعد التأكيد والتخزين |
| `refresh.py` | يشغّل الجلب ويحدّث `rates.json` و`central-bank.json` |
| `make_latest.py` | يبني `latest.json` و`news.json` و`history.jsonl` من الملفات المحفوظة (لا يعيد جلب الأسعار) |
| `server.py` | خادم محلي اختياري يعرض نفس البيانات عبر واجهة HTTP |
| `openapi.json` | توثيق واجهة `server.py` (للقراءة فقط) |
| `.github/workflows/refresh.yml` | المهمة التلقائية "Refresh rates" كل 30 دقيقة، مع تشغيل واحد في كل مرة |

## قواعد السوق الموازي

- المصدر الأساسي هو سعر سوق طرابلس (المشهد). مرجع عام (libyandinars.com) للمقارنة فقط، وليس سعر بيع مؤكداً.
- لا يُنشر سعر موازي جديد إلا إذا اتفق المصدران خلال 0.05. إذا كان الفرق بين 0.05 و0.15 تكون الحالة `pending`، وأكثر من 0.15 تكون `unconfirmed`، وفي الحالتين نبقي آخر قيمة صالحة.
- الموازي يجب أن يكون أعلى من السعر الرسمي المتوسط، وإلا تكون الحالة `unconfirmed`.
- عند تعذّر مصدر أو رفضه للطلب (مثل رمز 403)، نبقي آخر قيمة صالحة ونعلّمها `stale`. لا نتجاوز أي حجب.
- صفحة المشير الكاملة تُراجَع يدوياً فقط، ولا تُجلب آلياً.
- الأسعار استرشادية وليست عرض بيع أو شراء، وكل سعر مرفق بوقت نشره.

## التشغيل محلياً

```
python3 refresh.py && python3 make_latest.py
python3 server.py
```

عند فشل مصدر تُسجَّل الحالة في الملف ولا تُضاف أرقام جديدة. الخروج برمز غير صفري يعني عطلاً برمجياً فقط.
