نظام إدارة التدريب والتأهيل - نسخة الإنترنت

هذه النسخة جاهزة للنشر كخدمة ويب.
الملفات المهمة:
- app.py
- requirements.txt
- Procfile
- render.yaml

بيانات المدير الافتراضية:
اسم المستخدم: admin
كلمة المرور: 1234
يفضل تغيير ADMIN_PASSWORD أثناء النشر.

التشغيل محلياً:
pip install -r requirements.txt
python app.py

ثم افتح:
http://127.0.0.1:5000

النشر:
ملف render.yaml مجهز لإنشاء خدمة الويب وقاعدة PostgreSQL.
