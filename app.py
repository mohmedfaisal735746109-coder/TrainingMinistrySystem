import os
from io import BytesIO
import base64
import json
from html import escape
from datetime import datetime, date
from functools import wraps

from flask import (
    Flask,
    request,
    redirect,
    url_for,
    render_template_string,
    session,
    flash,
    jsonify,
    Response,
    send_from_directory,
    send_file
)

from werkzeug.security import generate_password_hash, check_password_hash

# مكتبات التقارير والتصدير
try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
except Exception:
    Workbook = None

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_RIGHT, TA_CENTER
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
except Exception:
    SimpleDocTemplate = None

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
except Exception:
    arabic_reshaper = None
    get_display = None


# ============================================================
# PostgreSQL
# ============================================================

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except Exception:
    psycopg2 = None
    RealDictCursor = None

try:
    from pywebpush import webpush, WebPushException
except Exception:
    webpush = None
    WebPushException = Exception


# ============================================================
# إعداد التطبيق
# ============================================================

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    "change-this-secret-key"
)

DB_URL = os.environ.get("DATABASE_URL")

BASE_DIR = os.path.dirname(
    os.path.abspath(__file__)
)


# ============================================================
# بيانات مدير النظام
# ============================================================

ADMIN_EMAIL = "mohmedfaisal735746109@gmail.com"

ADMIN_PASSWORD = os.environ.get(
    "ADMIN_PASSWORD",
    "779309335mm"
)


# ============================================================
# بيانات مدير النظام
# ============================================================

MANAGER_NAME = "محمد فيصل محمد أحمد"

MANAGER_JOB = "مدير إدارة التدريب والتأهيل"

MINISTRY_NAME = "وزارة التعليم العالي والبحث العلمي"


# ============================================================
# الاتصال بقاعدة البيانات
# ============================================================

def conn():

    if not DB_URL:
        raise RuntimeError(
            "DATABASE_URL غير موجود. يجب ربط التطبيق بقاعدة PostgreSQL في Render."
        )

    if psycopg2 is None:
        raise RuntimeError(
            "psycopg2-binary غير مثبت. أضفه إلى requirements.txt"
        )

    database_url = DB_URL

    if database_url.startswith("postgres://"):
        database_url = database_url.replace(
            "postgres://",
            "postgresql://",
            1
        )

    connection = psycopg2.connect(
        database_url
    )

    return connection, True


# ============================================================
# تنفيذ استعلامات قاعدة البيانات
# ============================================================

def q(sql, params=(), one=False, commit=False):

    connection, is_postgres = conn()

    cursor = None

    try:

        cursor = connection.cursor(
            cursor_factory=RealDictCursor
        )

        sql = sql.replace(
            "?",
            "%s"
        )

        cursor.execute(
            sql,
            params
        )

        if cursor.description is None:
            result = None

        elif one:
            result = cursor.fetchone()

        else:
            result = cursor.fetchall()

        if commit:
            connection.commit()

        return result

    except Exception:

        connection.rollback()

        raise

    finally:

        if cursor:
            cursor.close()

        connection.close()


# ============================================================
# إشعارات الهاتف عبر Web Push
# النسخة الحالية تتضمن الاشتراك والإرسال والتذكيرات المجدولة للدورات.
# ============================================================

def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _get_vapid_config():
    from py_vapid import Vapid
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    row = q(
        "SELECT * FROM push_config WHERE id=1",
        one=True
    )

    # Validate the persisted PEM before using it. Older/corrupted rows can
    # otherwise fail inside cryptography with an ASN.1 deserialization error.
    if row:
        try:
            raw_key = row["private_key"]
            if isinstance(raw_key, bytes):
                raw_key = raw_key.decode("utf-8")
            loaded_key = serialization.load_pem_private_key(
                raw_key.encode("utf-8") if isinstance(raw_key, str) else raw_key,
                password=None
            )
            if not isinstance(loaded_key, ec.EllipticCurvePrivateKey):
                raise ValueError("VAPID private key is not an EC key")
            if loaded_key.curve.name != "secp256r1":
                raise ValueError("VAPID private key must use P-256")
            if row["public_key"] and row["subscriber"]:
                return row
        except Exception:
            app.logger.exception(
                "Stored VAPID private key is invalid; generating a replacement key pair."
            )

    # Generate a matching P-256 private/public key pair and persist both.
    vapid = Vapid()
    vapid.generate_keys()

    private_key = vapid.private_pem().decode("utf-8")
    public_raw = vapid.public_key.public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint
    )
    public_key = _b64url(public_raw)
    subscriber = "mailto:" + ADMIN_EMAIL

    if row:
        q(
            """
            UPDATE push_config
            SET private_key=?, public_key=?, subscriber=?
            WHERE id=1
            """,
            (private_key, public_key, subscriber),
            commit=True
        )
    else:
        q(
            """
            INSERT INTO push_config(
                id, private_key, public_key, subscriber
            )
            VALUES(1, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (private_key, public_key, subscriber),
            commit=True
        )

    return q(
        "SELECT * FROM push_config WHERE id=1",
        one=True
    )


def _push_log_exists(employee_id, event_key):
    if not event_key:
        return False

    return q(
        """
        SELECT id
        FROM push_notification_log
        WHERE employee_id=? AND event_key=?
        """,
        (
            employee_id,
            event_key
        ),
        one=True
    ) is not None


def _record_push_sent(employee_id, event_key):
    if not event_key:
        return

    q(
        """
        INSERT INTO push_notification_log(
            employee_id,
            event_key,
            sent_at
        )
        VALUES(?, ?, ?)
        ON CONFLICT(employee_id, event_key) DO NOTHING
        """,
        (
            employee_id,
            event_key,
            datetime.now().strftime("%Y-%m-%d %H:%M")
        ),
        commit=True
    )


def _send_push(subscription, payload):
    if webpush is None:
        return False

    config = _get_vapid_config()
    from py_vapid import Vapid
    vapid_key = Vapid.from_pem(config["private_key"].encode("utf-8"))

    webpush(
        subscription_info=subscription,
        data=json.dumps(
            payload,
            ensure_ascii=False
        ),
        vapid_private_key=vapid_key,
        vapid_claims={
            "sub": config["subscriber"]
        },
        ttl=86400
    )

    return True


def _send_push_to_employee(
    employee_id,
    title,
    body,
    url="/employee",
    event_key=None
):
    rows = q(
        """
        SELECT *
        FROM push_subscriptions
        WHERE employee_id=?
        ORDER BY id
        """,
        (employee_id,)
    )

    sent = 0

    for row in rows:
        subscription = {
            "endpoint": row["endpoint"],
            "keys": {
                "p256dh": row["p256dh"],
                "auth": row["auth"]
            }
        }

        log_key = (
            f"{event_key}:subscription:{row['id']}"
            if event_key
            else None
        )

        if log_key and _push_log_exists(
            employee_id,
            log_key
        ):
            continue

        try:
            _send_push(
                subscription,
                {
                    "title": title,
                    "body": body,
                    "url": url
                }
            )

            _record_push_sent(
                employee_id,
                log_key
            )

            sent += 1

        except WebPushException as error:
            status_code = getattr(
                error,
                "status_code",
                None
            )

            if status_code in (404, 410):
                q(
                    """
                    DELETE FROM push_subscriptions
                    WHERE id=?
                    """,
                    (row["id"],),
                    commit=True
                )
            else:
                print(
                    "Push notification error:",
                    repr(error)
                )

        except Exception as error:
            print(
                "Push notification error:",
                repr(error)
            )

    return sent


def _send_push_to_all(
    title,
    body,
    url="/employee",
    event_key=None
):
    rows = q(
        """
        SELECT DISTINCT employee_id
        FROM push_subscriptions
        """
    )

    sent = 0

    for row in rows:
        sent += _send_push_to_employee(
            row["employee_id"],
            title,
            body,
            url,
            event_key
        )

    return sent


def send_scheduled_course_notifications():
    """
    يرسل تذكير اليوم السابق وتذكير بداية الدورة
    للموظفين الذين تمت الموافقة على تسجيلهم.
    """
    ensure_database()

    today = date.today()
    tomorrow = today.fromordinal(
        today.toordinal() + 1
    )

    courses = q(
        """
        SELECT *
        FROM courses
        WHERE start_date IS NOT NULL
          AND start_date <> ''
        """
    )

    sent = 0

    for course in courses:
        start_date = _parse_course_date(
            course["start_date"]
        )

        if not start_date:
            continue

        if start_date not in (
            today,
            tomorrow
        ):
            continue

        registrations = q(
            """
            SELECT employee_id
            FROM course_registrations
            WHERE course_id=?
              AND status='approved'
            """,
            (course["id"],)
        )

        for registration in registrations:
            employee_id = registration[
                "employee_id"
            ]

            if start_date == tomorrow:
                title = "⏰ تذكير بموعد الدورة"
                body = (
                    f"الدورة التي سجلت بها "
                    f"«{course['title']}» ستبدأ غداً "
                    f"بتاريخ {course['start_date']}. "
                    f"هل أنت مستعد للحضور؟"
                )
                event_key = (
                    f"course:{course['id']}:tomorrow"
                )

            else:
                title = "📚 موعد بداية الدورة"
                body = (
                    f"ستبدأ اليوم دورتك التدريبية "
                    f"«{course['title']}» "
                    f"بتاريخ {course['start_date']}. "
                    f"نتمنى لك حضوراً موفقاً."
                )
                event_key = (
                    f"course:{course['id']}:today"
                )

            sent += _send_push_to_employee(
                employee_id,
                title,
                body,
                "/employee/evaluations",
                event_key
            )

    return sent



# ============================================================
# تشغيل تذكيرات الدورات من خدمة مجانية خارجية
# ============================================================

@app.route("/tasks/send-course-notifications")
def scheduled_course_notifications_task():

    cron_secret = os.environ.get("PUSH_CRON_SECRET", "").strip()
    request_secret = request.args.get("key", "").strip()

    if not cron_secret or request_secret != cron_secret:
        return jsonify({
            "ok": False,
            "message": "غير مصرح."
        }), 403

    try:
        sent = send_scheduled_course_notifications()

        return jsonify({
            "ok": True,
            "sent": sent
        })

    except Exception as error:
        print(
            "Scheduled push notification error:",
            repr(error)
        )

        return jsonify({
            "ok": False,
            "message": "تعذر تنفيذ التذكيرات حالياً."
        }), 500

# ============================================================
# تهيئة قاعدة البيانات
# ============================================================

def init_db():

    connection, is_postgres = conn()

    cursor = None

    try:

        cursor = connection.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS employees(
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                department TEXT,
                job TEXT,
                phone TEXT,
                username TEXT UNIQUE,
                password_hash TEXT,
                last_seen TEXT
            )
            """
        )

        cursor.execute(
            """
            ALTER TABLE employees
            ADD COLUMN IF NOT EXISTS last_seen TEXT
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS courses(
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                trainer TEXT,
                start_date TEXT,
                end_date TEXT,
                place TEXT,
                seats INTEGER DEFAULT 0
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS messages(
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS attendance(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                course_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                date TEXT NOT NULL
            )
            """
        )

        # حافظة حضور الدورة اليومية
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS course_attendance(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                course_id INTEGER NOT NULL,
                attendance_date TEXT NOT NULL,
                employee_status TEXT NOT NULL DEFAULT 'حاضر',
                employee_marked_at TEXT,
                manager_status TEXT,
                manager_confirmed_at TEXT,
                system_finalized_at TEXT,
                UNIQUE(employee_id, course_id, attendance_date)
            )
            """
        )

        for column_name, column_type in [
            ("employee_status", "TEXT"),
            ("employee_marked_at", "TEXT"),
            ("manager_status", "TEXT"),
            ("manager_confirmed_at", "TEXT"),
            ("system_finalized_at", "TEXT"),
        ]:
            cursor.execute(
                f"ALTER TABLE course_attendance ADD COLUMN IF NOT EXISTS {column_name} {column_type}"
            )

        # جدول تقييم الموظفين بعد الدورات التدريبية
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS evaluations(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                course_id INTEGER NOT NULL,
                rating INTEGER NOT NULL,
                attendance_status TEXT,
                participation INTEGER,
                comprehension INTEGER,
                application INTEGER,
                benefit INTEGER,
                discipline INTEGER,
                final_score INTEGER,
                grade TEXT,
                strengths TEXT,
                notes TEXT,
                created_at TEXT NOT NULL
            )
            """
        )

        # ترقية جدول التقييمات القديم تلقائياً إذا كان موجوداً قبل إضافة الحقول الجديدة
        for column_name, column_type in [
            ("attendance_status", "TEXT"),
            ("participation", "INTEGER"),
            ("comprehension", "INTEGER"),
            ("application", "INTEGER"),
            ("benefit", "INTEGER"),
            ("discipline", "INTEGER"),
            ("final_score", "INTEGER"),
            ("grade", "TEXT"),
        ]:
            cursor.execute(
                f"ALTER TABLE evaluations ADD COLUMN IF NOT EXISTS {column_name} {column_type}"
            )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS training_needs(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                course_name TEXT NOT NULL,
                priority TEXT,
                reason TEXT,
                notes TEXT,
                status TEXT DEFAULT 'جديد',
                created_at TEXT NOT NULL
            )
            """
        )

        # جدول تنبيهات الدورات التدريبية الجديدة
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications(
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        # اشتراكات إشعارات الهاتف لكل موظف/جهاز
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS push_subscriptions(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                active BOOLEAN NOT NULL DEFAULT TRUE
            )
            """
        )

        # ترقية جدول اشتراكات الإشعارات القديم إذا كان موجوداً قبل إضافة عمود active
        cursor.execute(
            """
            ALTER TABLE push_subscriptions
            ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE
            """
        )

        # ترقية قواعد البيانات السابقة التي لا تحتوي على updated_at
        cursor.execute(
            """
            ALTER TABLE push_subscriptions
            ADD COLUMN IF NOT EXISTS updated_at TEXT
            """
        )
        cursor.execute(
            """
            UPDATE push_subscriptions
            SET updated_at = created_at
            WHERE updated_at IS NULL
            """
        )

        # مفاتيح VAPID الخاصة بإرسال الإشعارات
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS push_config(
                id INTEGER PRIMARY KEY,
                private_key TEXT NOT NULL,
                public_key TEXT NOT NULL,
                subscriber TEXT NOT NULL
            )
            """
        )

        # منع إرسال نفس التذكير أكثر من مرة لنفس الموظف
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS push_notification_log(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                event_key TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                UNIQUE(employee_id, event_key)
            )
            """
        )

        # مراسلات الموظفين مع مدير النظام
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS employee_messages(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'جديدة',
                reply TEXT,
                replied_at TEXT,
                created_at TEXT NOT NULL
            )
            """
        )

        # محادثة مباشرة بين المدير والموظف
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS direct_messages(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                sender_role TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL,
                read_at TEXT
            )
            """
        )

        # ترقية جدول المحادثات المباشرة القديم إذا كان موجوداً قبل إضافة read_at
        cursor.execute(
            """
            ALTER TABLE direct_messages
            ADD COLUMN IF NOT EXISTS read_at TEXT
            """
        )

        # جدول تسجيل الموظفين في الدورات التدريبية
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS course_registrations(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                course_id INTEGER NOT NULL,
                registered_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                UNIQUE(employee_id, course_id)
            )
            """
        )

        # إضافة حالة الطلب للجدول القديم إذا كان الجدول موجوداً من إصدار سابق
        cursor.execute(
            """
            ALTER TABLE course_registrations
            ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending'
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS training_evaluations(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                course_id INTEGER NOT NULL,
                pre_completed_at TEXT,
                pre_current_knowledge TEXT,
                pre_experience TEXT,
                pre_confidence TEXT,
                pre_expectations TEXT,
                pre_goals TEXT,
                pre_needs TEXT,
                post_completed_at TEXT,
                post_learning TEXT,
                post_application TEXT,
                post_benefit TEXT,
                post_confidence TEXT,
                post_change TEXT,
                post_strengths TEXT,
                post_challenges TEXT,
                post_recommendations TEXT,
                post_self_participation TEXT,
                post_self_comprehension TEXT,
                post_self_application TEXT,
                post_self_discipline TEXT,
                post_self_overall TEXT,
                manager_completed_at TEXT,
                manager_attendance TEXT,
                manager_participation TEXT,
                manager_comprehension TEXT,
                manager_application TEXT,
                manager_discipline TEXT,
                manager_overall INTEGER,
                manager_rating TEXT,
                manager_notes TEXT,
                UNIQUE(employee_id, course_id)
            )
            """
        )

        # إضافة أعمدة التقييم تدريجياً إذا كانت القاعدة تحتوي على جدول تقييم قديم
        evaluation_columns = [
            ("pre_completed_at", "TEXT"),
            ("pre_current_knowledge", "TEXT"),
            ("pre_experience", "TEXT"),
            ("pre_confidence", "TEXT"),
            ("pre_expectations", "TEXT"),
            ("pre_goals", "TEXT"),
            ("pre_needs", "TEXT"),
            ("post_completed_at", "TEXT"),
            ("post_learning", "TEXT"),
            ("post_application", "TEXT"),
            ("post_benefit", "TEXT"),
            ("post_confidence", "TEXT"),
            ("post_change", "TEXT"),
            ("post_strengths", "TEXT"),
            ("post_challenges", "TEXT"),
            ("post_recommendations", "TEXT"),
            ("post_self_participation", "TEXT"),
            ("post_self_comprehension", "TEXT"),
            ("post_self_application", "TEXT"),
            ("post_self_discipline", "TEXT"),
            ("post_self_overall", "TEXT"),
            ("manager_completed_at", "TEXT"),
            ("manager_attendance", "TEXT"),
            ("manager_participation", "TEXT"),
            ("manager_comprehension", "TEXT"),
            ("manager_application", "TEXT"),
            ("manager_discipline", "TEXT"),
            ("manager_overall", "INTEGER"),
            ("manager_rating", "TEXT"),
            ("manager_notes", "TEXT")
        ]

        for column_name, column_type in evaluation_columns:
            cursor.execute(
                f"ALTER TABLE training_evaluations ADD COLUMN IF NOT EXISTS {column_name} {column_type}"
            )

        cursor.execute(
            """
            UPDATE course_registrations
            SET status='pending'
            WHERE status IS NULL OR status=''
            """
        )

        connection.commit()

    except Exception:

        connection.rollback()

        raise

    finally:

        if cursor:
            cursor.close()

        connection.close()


# ============================================================
# إنشاء / تحديث حساب مدير النظام
# ============================================================

def seed_admin():

    password_hash = generate_password_hash(
        ADMIN_PASSWORD
    )

    old_admin = q(
        """
        SELECT id
        FROM employees
        WHERE username=?
        """,
        ("admin",),
        one=True
    )

    if old_admin:

        existing_email = q(
            """
            SELECT id
            FROM employees
            WHERE username=?
            AND id<>?
            """,
            (
                ADMIN_EMAIL,
                old_admin["id"]
            ),
            one=True
        )

        if not existing_email:

            q(
                """
                UPDATE employees
                SET username=?,
                    password_hash=?,
                    name=?,
                    job=?
                WHERE id=?
                """,
                (
                    ADMIN_EMAIL,
                    password_hash,
                    "مدير النظام",
                    MANAGER_JOB,
                    old_admin["id"]
                ),
                commit=True
            )

        return

    existing_admin = q(
        """
        SELECT id
        FROM employees
        WHERE username=?
        """,
        (ADMIN_EMAIL,),
        one=True
    )

    if existing_admin:

        q(
            """
            UPDATE employees
            SET password_hash=?,
                name=?,
                job=?
            WHERE id=?
            """,
            (
                password_hash,
                "مدير النظام",
                MANAGER_JOB,
                existing_admin["id"]
            ),
            commit=True
        )

        return

    q(
        """
        INSERT INTO employees(
            name,
            job,
            username,
            password_hash
        )
        VALUES(
            ?,
            ?,
            ?,
            ?
        )
        """,
        (
            "مدير النظام",
            MANAGER_JOB,
            ADMIN_EMAIL,
            password_hash
        ),
        commit=True
    )


# ============================================================
# تهيئة قاعدة البيانات مرة واحدة قبل أول طلب
# ============================================================

_db_ready = False


def ensure_database():

    global _db_ready

    if _db_ready:
        return

    init_db()
    seed_admin()

    _db_ready = True


@app.before_request
def prepare_database():

    ensure_database()


# ============================================================
# CSS
# ============================================================

CSS = """
*{
    box-sizing:border-box;
}

html{
    font-size:20px;
}

body{
    font-family:Tahoma,Arial,sans-serif;
    background:#f4f7fa;
    margin:0;
    direction:rtl;
    color:#17212b;
    font-size:20px;
    line-height:1.8;
}

header{
    background:#123b5d;
    color:#fff;
    padding:22px;
    text-align:center;
}

header h1{
    margin:0 0 8px 0;
    font-size:2.2rem !important;
}

.ministry-name{
    font-size:20px !important;
    margin-top:4px;
}

.manager-box{
    margin:14px auto 0;
    padding:12px 20px;
    background:rgba(255,255,255,.12);
    border-radius:9px;
    display:block;
    width:fit-content;
    max-width:100%;
}

.manager-box strong{
    display:block;
    font-size:20px !important;
}

.manager-box span{
    display:block;
    font-size:18px !important;
    margin-top:4px;
}

nav{
    background:#fff;
    padding:14px;
    text-align:center;
    box-shadow:0 2px 8px #ddd;
    position:sticky;
    top:0;
    z-index:3;
}

nav a{
    color:#123b5d;
    text-decoration:none;
    font-weight:bold;
    margin:0 7px;
    font-size:20px !important;
}

main{
    width:100%;
    max-width:1100px;
    margin:24px auto;
    padding:0 14px;
    overflow-x:auto;
}

.grid{
    display:grid;
    grid-template-columns:repeat(
        auto-fit,
        minmax(190px,1fr)
    );
    gap:15px;
}

.card,
.form{
    background:#fff;
    padding:20px;
    border-radius:12px;
    box-shadow:0 2px 10px #dfe5ea;
    margin-bottom:16px;
}

.big{
    font-size:32px !important;
    font-weight:bold;
    color:#123b5d;
}

input,
textarea,
select{
    width:100%;
    padding:13px !important;
    margin:7px 0 14px;
    border:1px solid #ccd5dd;
    border-radius:7px;
    background:#fff;
    font-family:Arial,sans-serif;
    font-size:20px !important;
    line-height:1.7;
    min-height:52px;
    box-sizing:border-box;
}

button,
.btn{
    background:#123b5d;
    color:#fff;
    border:0;
    border-radius:7px;
    padding:13px 20px !important;
    cursor:pointer;
    text-decoration:none;
    display:inline-block;
    font-family:Arial,sans-serif;
    font-size:20px !important;
    line-height:1.6;
    min-height:52px;
}

button:hover,
.btn:hover{
    opacity:.92;
}

table{
    width:100%;
    min-width:760px;
    border-collapse:collapse;
    background:#fff;
    margin-bottom:20px;
    font-size:20px !important;
    table-layout:auto;
}

th,
td{
    padding:13px !important;
    border-bottom:1px solid #e1e5e8;
    text-align:right;
    font-size:20px !important;
    line-height:1.7;
    white-space:nowrap;
    word-break:normal;
    overflow-wrap:normal;
}

/* منع تكسير كلمات الجداول على الهاتف وجعل بيانات الجدول كاملة وواضحة */
@media(max-width:650px){
    table{
        min-width:760px;
        width:max-content;
        max-width:none;
    }
}

th{
    background:#eaf0f5;
    font-weight:bold;
}

.alert{
    background:#fff2cc;
    padding:14px;
    border-radius:8px;
    margin-bottom:12px;
    font-size:20px !important;
    line-height:1.8;
}

.empty{
    background:#fff;
    padding:20px;
    border-radius:10px;
    text-align:center;
    color:#666;
    font-size:20px !important;
}

.login-box{
    max-width:430px;
    margin:30px auto;
}

.login-title{
    text-align:center;
    color:#123b5d;
    margin-bottom:20px;
    font-size:1.7rem !important;
}

.small{
    color:#666;
    font-size:17px !important;
}

html,
body{
    font-size:20px !important;
}

body,
p,
span,
li,
label,
div{
    line-height:1.8;
}

h1{
    font-size:2.2rem !important;
}

h2{
    font-size:1.8rem !important;
}

h3{
    font-size:1.5rem !important;
}

nav,
nav a,
nav button,
a{
    font-size:20px !important;
}

.card,
.box,
.container,
.content,
table,
th,
td,
label,
p,
span,
li{
    font-size:20px !important;
}

input,
select,
textarea{
    font-size:20px !important;
    line-height:1.7 !important;
    padding:13px !important;
    min-height:52px !important;
    box-sizing:border-box;
}

button,
.btn,
input[type="submit"],
input[type="button"]{
    font-size:20px !important;
    line-height:1.6 !important;
    padding:13px 20px !important;
    min-height:52px !important;
}

th{
    font-size:20px !important;
    font-weight:bold;
}

td{
    font-size:20px !important;
}

.flash,
.alert{
    font-size:20px !important;
    line-height:1.8 !important;
}

@media(max-width:650px){

    html{
        font-size:20px !important;
    }

    body{
        font-size:20px !important;
        line-height:1.8 !important;
    }

    header h1{
        font-size:1.8rem !important;
    }

    .ministry-name{
        font-size:19px !important;
    }

    .manager-box strong{
        font-size:19px !important;
    }

    .manager-box span{
        font-size:18px !important;
    }

    nav{
        padding:12px 8px;
    }

    nav a{
        display:inline-block;
        margin:6px 3px;
        font-size:18px !important;
    }

    main{
        padding:0 10px;
    }

    h1{
        font-size:1.8rem !important;
    }

    h2{
        font-size:1.55rem !important;
    }

    h3{
        font-size:1.35rem !important;
    }

    .card,
    .form,
    p,
    span,
    label,
    li{
        font-size:19px !important;
    }

    input,
    select,
    textarea,
    button,
    .btn{
        font-size:19px !important;
        min-height:52px !important;
    }

    table{
        font-size:19px !important;    }

    th,
    td{
        font-size:19px !important;
        padding:11px !important;
    }

    .alert,
    .empty{
        font-size:19px !important;
    }
}
"""


# ============================================================
# الصفحة العامة
# ============================================================

def page(title, body):

    flashed_messages = session.pop(
        "_flashes",
        []
    )

    alerts = ""

    for item in flashed_messages:

        if isinstance(item, (list, tuple)):
            message = item[-1]
        else:
            message = item

        alerts += (
            f"<div class='alert'>{message}</div>"
        )

    template = """
    <!doctype html>
    <html lang="ar" dir="rtl">

    <head>

        <meta charset="utf-8">

        <meta
            name="viewport"
            content="width=device-width,initial-scale=1"
        >

        <title>{{ title }}</title>

        <style>
            {{ css|safe }}
        </style>

    </head>

    <body>

    <header>

        <h1>
            نظام إدارة التدريب والتأهيل
        </h1>

        <div class="ministry-name">
            {{ ministry_name }}
        </div>

        <div class="manager-box">

            <strong>
                مدير النظام: {{ manager_name }}
            </strong>

            <span>
                {{ manager_job }}
            </span>

        </div>

    </header>

    <nav>

        {% if session.get('role') == 'admin' %}

            <a href="/">
                الرئيسية
            </a>

            <a href="/employees">
                الموظفون
            </a>

            <a href="/courses">
                الدورات
            </a>

            <a href="/attendance">
                الحضور
            </a>

            <a href="/messages">
                التعاميم
            </a>

            <a href="/employee-messages">
                📩 رسائل الموظفين
                <span id="adminUnreadBadge" style="display:none;background:#d93025;color:#fff;border-radius:999px;padding:3px 10px;font-size:15px;font-weight:bold;margin-right:5px;white-space:normal;">رسالة غير مقروءة</span>
            </a>

            <a href="/training-needs/admin">
                استبانة الاحتياج التدريبي
            </a>

            <a href="/admin/evaluations">
                تقييم الموظفين
            </a>

            <a href="/reports">
                التقارير والسجلات
            </a>

            <a href="/logout">
                خروج
            </a>

        {% elif session.get('role') == 'employee' %}

            <a href="/employee">
                بوابتي
            </a>

            <a href="/employee#available-courses">
                📚 الدورات المتوفرة
            </a>

            <a href="/training-needs">
                استبانة الاحتياج التدريبي
            </a>

            <a href="/employee/evaluations">
                تقييماتي قبل وبعد الدورات
            </a>

            <a href="/employee/course-attendance">
                حافظة حضور الدورة
            </a>

            <a href="/employee/training-record">
                🎓 سجلي التدريبي
            </a>

            <a href="/employee/messages">
                ✉️ مراسلة مدير النظام
                <span id="employeeUnreadBadge" style="display:none;background:#d93025;color:#fff;border-radius:999px;padding:3px 10px;font-size:15px;font-weight:bold;margin-right:5px;white-space:normal;">رسالة غير مقروءة</span>
            </a>

            <a href="/logout">
                خروج
            </a>

        {% else %}

            <a href="/admin-login">
                دخول الإدارة
            </a>

            <a href="/employee-login">
                دخول الموظفين
            </a>

        {% endif %}

    </nav>

    <main>

        <h2>
            {{ title }}
        </h2>

        {{ alerts|safe }}

        {{ body|safe }}

    </main>

    {% if session.get('role') == 'admin' %}
    <script>
    (function(){
        let lastUnread = 0;

        async function checkAdminMessages(){
            try{
                const response = await fetch("/api/admin/unread-direct-count",{cache:"no-store"});
                if(!response.ok) return;
                const data = await response.json();
                const count = Number(data.count || 0);
                const badge = document.getElementById("adminUnreadBadge");

                const senderName = String(data.latest_sender_name || "").trim();

                if(badge){
                    badge.textContent = count > 0
                        ? (senderName
                            ? "🔴 رسالة غير مقروءة من الموظف: " + senderName + (count > 1 ? " (" + count + ")" : "")
                            : "🔴 رسالة غير مقروءة من موظف" + (count > 1 ? " (" + count + ")" : ""))
                        : "";
                    badge.style.display = count > 0 ? "inline-block" : "none";
                    badge.title = senderName
                        ? "رسالة غير مقروءة من الموظف: " + senderName
                        : "رسالة غير مقروءة من موظف";
                    badge.style.cursor = count > 0 ? "pointer" : "default";
                    badge.onclick = count > 0 && data.latest_employee_id
                        ? function(event){
                            if(event){
                                event.preventDefault();
                                event.stopPropagation();
                            }
                            window.location.href = "/admin/employee-chat/" + data.latest_employee_id;
                        }
                        : null;
                }

                if(count > lastUnread && lastUnread >= 0 && "Notification" in window && Notification.permission === "granted"){
                    try{
                        new Notification(
                            senderName
                                ? "📩 رسالة واردة من: " + senderName
                                : "📩 رسالة واردة من موظف",{
                            body: senderName
                                ? "رسالة جديدة من الموظف: " + senderName + " — اضغط لفتح رسائل الموظفين."
                                : "لديك رسالة جديدة من موظف. اضغط لفتح رسائل الموظفين.",
                            icon:"/static/icon-192.png",
                            tag:"admin-direct-messages"
                        });
                    }catch(e){}
                }
                lastUnread = count;
            }catch(e){}
        }

        async function subscribeAdminPush(){
            try{
                if(!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return;
                if(Notification.permission !== "granted") return;

                const registration = await navigator.serviceWorker.register("/sw.js",{scope:"/"});
                const ready = await navigator.serviceWorker.ready;
                const keyResponse = await fetch("/push/public-key",{cache:"no-store"});
                if(!keyResponse.ok) return;
                const keyData = await keyResponse.json();
                if(!keyData.public_key) return;

                function urlBase64ToUint8Array(base64String){
                    const padding="=".repeat((4-base64String.length%4)%4);
                    const base64=(base64String+padding).replace(/-/g,"+").replace(/_/g,"/");
                    const rawData=window.atob(base64);
                    return Uint8Array.from([...rawData].map(char=>char.charCodeAt(0)));
                }

                const key=urlBase64ToUint8Array(keyData.public_key);
                let subscription=await ready.pushManager.getSubscription();
                if(!subscription){
                    subscription=await ready.pushManager.subscribe({
                        userVisibleOnly:true,
                        applicationServerKey:key
                    });
                }

                await fetch("/push/subscribe",{
                    method:"POST",
                    headers:{"Content-Type":"application/json"},
                    body:JSON.stringify(subscription)
                });
            }catch(e){}
        }

        checkAdminMessages();
        setInterval(checkAdminMessages,5000);
        subscribeAdminPush();
    })();
    </script>
    {% endif %}

    {% if session.get('role') == 'employee' %}
    <script>
    (function(){
        let lastUnread = 0;

        async function checkEmployeeMessages(){
            try{
                const response = await fetch("/api/employee/unread-direct-count",{cache:"no-store"});
                if(!response.ok) return;
                const data = await response.json();
                const count = Number(data.count || 0);
                const badge = document.getElementById("employeeUnreadBadge");

                if(badge){
                    badge.textContent = count > 0
                        ? "🔴 رسالة غير مقروءة من مدير النظام" + (count > 1 ? " (" + count + ")" : "")
                        : "";
                    badge.style.display = count > 0 ? "inline-block" : "none";
                    badge.title = count > 0 ? "لديك رسالة غير مقروءة من مدير النظام" : "";
                    badge.style.cursor = count > 0 ? "pointer" : "default";
                    badge.onclick = count > 0
                        ? function(event){
                            if(event){
                                event.preventDefault();
                                event.stopPropagation();
                            }
                            window.location.href = "/employee/messages";
                        }
                        : null;
                }

                if(count > lastUnread && lastUnread >= 0 && "Notification" in window && Notification.permission === "granted"){
                    try{
                        new Notification("📩 رسالة جديدة من مدير النظام",{
                            body:"لديك رسالة غير مقروءة من مدير النظام — اضغط لفتح الرسالة.",
                            icon:"/static/ministry_header.jpg",
                            tag:"employee-direct-messages"
                        });
                    }catch(e){}
                }

                lastUnread = count;
            }catch(e){}
        }

        checkEmployeeMessages();
        setInterval(checkEmployeeMessages,5000);

        async function heartbeat(){
            try{
                await fetch("/api/employee/heartbeat",{
                    method:"POST",
                    headers:{"Content-Type":"application/json"},
                    body:"{}",
                    cache:"no-store"
                });
            }catch(e){}
        }
        heartbeat();
        setInterval(heartbeat,20000);
        document.addEventListener("visibilitychange",function(){
            if(!document.hidden){ heartbeat(); }
        });
    })();
    </script>
    {% endif %}

    </body>
    </html>
    """

    return render_template_string(
        template,
        title=title,
        body=body,
        alerts=alerts,
        css=CSS,
        ministry_name=MINISTRY_NAME,
        manager_name=MANAGER_NAME,
        manager_job=MANAGER_JOB
    )


# ============================================================
# التحقق من دخول المدير
# ============================================================

def admin_required(fn):

    @wraps(fn)
    def wrap(*args, **kwargs):

        if session.get("role") != "admin":

            return redirect(
                url_for("login")
            )

        return fn(*args, **kwargs)

    return wrap


# ============================================================
# التحقق من دخول الموظف
# ============================================================

def emp_required(fn):

    @wraps(fn)
    def wrap(*args, **kwargs):

        if session.get("role") != "employee":

            return redirect(
                url_for("employee_login")
            )

        return fn(*args, **kwargs)

    return wrap


# ============================================================
# دخول الإدارة
# ============================================================

@app.route(
    "/admin-login",
    methods=["GET", "POST"]
)
def login():

    if session.get("role") == "admin":

        return redirect(
            url_for("home")
        )

    if request.method == "POST":

        username = request.form.get(
            "username",
            ""
        ).strip()

        password = request.form.get(
            "password",
            ""
        )

        try:

            row = q(
                """
                SELECT *
                FROM employees
                WHERE username=?
                """,
                (username,),
                one=True
            )

        except Exception as error:

            return page(
                "خطأ في قاعدة البيانات",
                f"""
                <div class="alert">
                    تعذر الاتصال بقاعدة البيانات.
                    <br>
                    تأكد من إعداد DATABASE_URL في Render.
                    <br><br>
                    <small>{str(error)}</small>
                </div>

                <div class="form login-box">

                    <a
                        class="btn"
                        href="/admin-login"
                    >
                        العودة إلى تسجيل دخول المدير
                    </a>

                </div>
                """
            )

        if (
            row
            and username == ADMIN_EMAIL
            and row["password_hash"]
            and check_password_hash(
                row["password_hash"],
                password
            )
        ):

            session.clear()

            session["role"] = "admin"

            session["employee_id"] = row["id"]

            session["manager_name"] = MANAGER_NAME

            return redirect(
                url_for("admin_dashboard")
            )

        flash(
            "البريد الإلكتروني أو كلمة المرور غير صحيحة"
        )

    body = """
    <div class="form login-box">

        <h3 class="login-title">
            👨‍💼 تسجيل دخول مدير النظام
        </h3>

        <form
            method="post"
            action="/admin-login"
        >

            <label>
                البريد الإلكتروني لمدير النظام
            </label>

            <input
                name="username"
                type="email"
                autocomplete="username"
                placeholder="البريد الإلكتروني"
                required
            >

            <label>
                كلمة المرور
            </label>

            <input
                name="password"
                type="password"
                autocomplete="current-password"
                placeholder="كلمة المرور"
                required
            >

            <button
                type="submit"
                style="width:100%;margin-top:10px"
            >
                دخول مدير النظام
            </button>

        </form>

        <div
            class="alert"
            style="margin-top:15px"
        >
            يرجى إدخال بيانات الدخول الخاصة بمدير النظام.
        </div>

    </div>
    """

    return page(
        "دخول مدير النظام",
        body
    )


# ============================================================
# API تسجيل دخول الإدارة
# ============================================================

@app.route(
    "/api/login",
    methods=["POST"]
)
def api_login():

    data = request.get_json(
        silent=True
    ) or {}

    username = str(
        data.get(
            "username",
            ""
        )
    ).strip()

    password = str(
        data.get(
            "password",
            ""
        )
    )

    row = q(
        """
        SELECT *
        FROM employees
        WHERE username=?
        """,
        (username,),
        one=True
    )

    if (
        row
        and username == ADMIN_EMAIL
        and row["password_hash"]
        and check_password_hash(
            row["password_hash"],
            password
        )
    ):

        session.clear()

        session["role"] = "admin"

        session["employee_id"] = row["id"]

        session["manager_name"] = MANAGER_NAME

        return jsonify(
            {
                "success": True,
                "redirect": "/"
            }
        )

    return jsonify(
        {
            "success": False,
            "message": "بيانات الدخول غير صحيحة"
        }
    ), 401


# ============================================================
# دخول الموظفين
# ============================================================

@app.route(
    "/employee-login",
    methods=["GET", "POST"]
)
def employee_login():

    if request.method == "POST":

        email = request.form.get(
            "username",
            ""
        ).strip()

        password = request.form.get(
            "password",
            ""
        )

        row = q(
            """
            SELECT *
            FROM employees
            WHERE username=?
            """,
            (email,),
            one=True
        )

        if (
            row
            and email != "admin"
            and email != ADMIN_EMAIL
            and row["password_hash"]
            and check_password_hash(
                row["password_hash"],
                password
            )
        ):

            session.clear()

            session["role"] = "employee"

            session["employee_id"] = row["id"]

            return redirect(
                url_for("employee_portal")
            )

        flash(
            "البريد الإلكتروني أو كلمة المرور غير صحيحة"
        )

    body = """
    <div class="form login-box">

        <h3 class="login-title">
            تسجيل دخول الموظفين
        </h3>

        <form method="post">

            <label>
                البريد الإلكتروني
            </label>

            <input
                name="username"
                type="email"
                autocomplete="username"
                placeholder="البريد الإلكتروني"
                required
            >

            <label>
                كلمة المرور
            </label>

            <input
                name="password"
                type="password"
                autocomplete="current-password"
                placeholder="كلمة المرور"
                required
            >

            <button
                type="submit"
                style="width:100%"
            >
                دخول الموظف
            </button>

        </form>

    </div>
    """

    return page(
        "دخول الموظفين",
        body
    )


# ============================================================
# تسجيل الخروج
# ============================================================

@app.route("/logout")
def logout():

    role = session.get("role")

    session.clear()

    if role == "employee":

        return redirect(
            url_for("employee_login")
        )

    return redirect(
        url_for("login")
    )


# ============================================================
# manifest.json
# ============================================================

@app.route("/manifest.json")
def manifest():

    return send_from_directory(
        BASE_DIR,
        "manifest.json"
    )


# ============================================================
# Service Worker
# ============================================================

@app.route("/sw.js")
def service_worker():
    sw_path = os.path.join(BASE_DIR, "sw.js")

    try:
        with open(sw_path, "r", encoding="utf-8") as sw_file:
            sw_content = sw_file.read()
    except Exception as error:
        app.logger.exception("Failed to load service worker: %s", error)
        return Response(
            "Service Worker not found.",
            status=404,
            mimetype="text/plain"
        )

    return Response(
        sw_content,
        mimetype="application/javascript",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
        }
    )


# ============================================================
# لوحة إدارة المدير
# ============================================================

@app.route("/admin-dashboard")
@admin_required
def admin_dashboard():

    body = """
    <section class="card">

        <h2>
            مرحباً بك في نظام إدارة التدريب والتأهيل
        </h2>

        <p>
            لوحة الإدارة الرئيسية لوزارة التعليم العالي والبحث العلمي
        </p>

    </section>


    <div class="grid">

        <!-- الموظفون -->

        <div class="card">

            <div class="big">
                👥
            </div>

            <h3>
                الموظفون
            </h3>

            <p>
                إدارة الموظفين وإنشاء حساباتهم.
            </p>

            <a
                class="btn"
                href="/employees"
            >
                فتح إدارة الموظفين
            </a>

        </div>


        <!-- الدورات -->

        <div class="card">

            <div class="big">
                📚
            </div>

            <h3>
                الدورات التدريبية
            </h3>

            <p>
                إضافة وإدارة الدورات التدريبية.
            </p>

            <a
                class="btn"
                href="/courses"
            >
                فتح الدورات
            </a>

        </div>


        <!-- الحضور -->

        <div class="card">

            <div class="big">
                📝
            </div>

            <h3>
                الحضور والغياب
            </h3>

            <p>
                متابعة حضور الموظفين في البرامج التدريبية.
            </p>

            <a
                class="btn"
                href="/attendance"
            >
                فتح الحضور
            </a>

        </div>


        <!-- التعاميم -->

        <div class="card">

            <div class="big">
                📢
            </div>

            <h3>
                التعاميم والتواصل
            </h3>

            <p>
                نشر وإدارة التعاميم والرسائل.
            </p>

            <a
                class="btn"
                href="/messages"
            >
                فتح التعاميم
            </a>

        </div>


        <!-- الاستبانة -->

        <div class="card">

            <div class="big">
                📋
            </div>

            <h3>
                استبانة الاحتياج التدريبي
            </h3>

            <p>
                الاطلاع على احتياجات الموظفين التدريبية
                ومراجعة طلبات الدورات وتحديث حالتها.
            </p>

            <a
                class="btn"
                href="/training-needs/admin"
            >
                إدارة الاستبانة
            </a>

        </div>


        <!-- تقييم الموظفين -->

        <div class="card">

            <div class="big">
                ⭐
            </div>

            <h3>
                تقييم الموظفين
            </h3>

            <p>
                تقييم الموظفين بعد إتمام الدورات التدريبية ومتابعة مستوى الاستفادة.
            </p>

            <a
                class="btn"
                href="/evaluations"
            >
                فتح تقييم الموظفين
            </a>

        </div>


        <!-- تقييم الموظفين -->

        <div class="card">

            <div class="big">
                📊
            </div>

            <h3>
                تقييم الموظفين قبل وبعد الدورات
            </h3>

            <p>
                متابعة التقييم القبلي والبعدي واستكمال التقييم النهائي للموظفين.
            </p>

            <a
                class="btn"
                href="/admin/evaluations"
            >
                فتح تقييمات الموظفين
            </a>

        </div>


        <!-- التقارير والسجلات -->

        <div class="card">

            <div class="big">
                📄
            </div>

            <h3>
                التقارير والسجلات التدريبية
            </h3>

            <p>
                استخراج تقارير التدريب بصيغة Excel وPDF ومتابعة السجل التدريبي للموظفين.
            </p>

            <a
                class="btn"
                href="/reports"
            >
                فتح التقارير
            </a>

        </div>


        <!-- مدير النظام -->

        <div class="card">

            <div class="big">
                👨‍💼
            </div>

            <h3>
                مدير النظام
            </h3>

            <p>
                {{ manager_name }}
            </p>

            <p>
                {{ manager_job }}
            </p>

        </div>

    </div>
    """

    return render_template_string(
        """
        <!doctype html>
        <html lang="ar" dir="rtl">

        <head>

            <meta charset="utf-8">

            <meta
                name="viewport"
                content="width=device-width,initial-scale=1"
            >

            <title>
                لوحة إدارة النظام
            </title>

            <style>
                {{ css|safe }}
            </style>

        </head>

        <body>

        <header>

            <h1>
                نظام إدارة التدريب والتأهيل
            </h1>

            <div class="ministry-name">
                {{ ministry_name }}
            </div>

            <div class="manager-box">

                <strong>
                    مدير النظام: {{ manager_name }}
                </strong>

                <span>
                    {{ manager_job }}
                </span>

            </div>

        </header>

        <nav>

            <a href="/">
                الرئيسية
            </a>

            <a href="/employees">
                الموظفون
            </a>

            <a href="/courses">
                الدورات
            </a>

            <a href="/attendance">
                الحضور
            </a>

            <a href="/messages">
                التعاميم
            </a>

            <a href="/employee-messages">
                📩 رسائل الموظفين
            </a>

            <a href="/training-needs/admin">
                استبانة الاحتياج التدريبي
            </a>

            <a href="/evaluations">
                تقييم الموظفين
            </a>

            <a href="/logout">
                خروج
            </a>

        </nav>

        <main>

            {{ body|safe }}

        </main>

        </body>

        </html>
        """,
        body=body,
        css=CSS,
        ministry_name=MINISTRY_NAME,
        manager_name=MANAGER_NAME,
        manager_job=MANAGER_JOB
    )


# ============================================================
# الصفحة الرئيسية
# ============================================================

@app.route("/")
def home():
    # مدير النظام بعد تسجيل الدخول
    # ينتقل مباشرة إلى لوحة الإدارة الجميلة
    if session.get("role") == "admin":

        return redirect(
            url_for("admin_dashboard")
        )

    # الموظف بعد تسجيل الدخول
    if session.get("role") == "employee":

        return redirect(
            url_for("employee_portal")
        )

    # غير مسجل الدخول:
    # عرض واجهة الدخول الأصلية الجميلة
    index_path = os.path.join(
        BASE_DIR,
        "index.html"
    )

    if not os.path.exists(index_path):

        return page(
            "نظام إدارة التدريب والتأهيل",
            """
            <div class="card">

                <h3>
                    مرحباً بكم
                </h3>

                <p>
                    ملف index.html غير موجود حالياً.
                </p>

            </div>
            """
        )

    with open(
        index_path,
        "r",
        encoding="utf-8"
    ) as file:

        return file.read()


# ============================================================
# إدارة الموظفين
# ============================================================

@app.route(
    "/employees",
    methods=["GET", "POST"]
)
@admin_required
def employees():

    if request.method == "POST":

        name = request.form.get(
            "name",
            ""
        ).strip()

        department = request.form.get(
            "department",
            ""
        ).strip()

        job = request.form.get(
            "job",
            ""
        ).strip()

        phone = request.form.get(
            "phone",
            ""
        ).strip()

        username = request.form.get(
            "username",
            ""
        ).strip()

        password = request.form.get(
            "password",
            ""
        ).strip()

        if not name or not username or not password:

            flash(
                "يرجى تعبئة البيانات المطلوبة."
            )

            return redirect(
                url_for("employees")
            )

        password_hash = generate_password_hash(
            password
        )

        try:

            q(
                """
                INSERT INTO employees
                (
                    name,
                    department,
                    job,
                    phone,
                    username,
                    password_hash
                )
                VALUES
                (
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    name,
                    department,
                    job,
                    phone,
                    username,
                    password_hash
                ),
                commit=True
            )

            flash(
                "تمت إضافة الموظف وإنشاء الحساب بنجاح."
            )

        except Exception:

            flash(
                "تعذر إضافة الموظف. قد يكون البريد الإلكتروني / اسم المستخدم مستخدماً من قبل."
            )

        return redirect(
            url_for("employees")
        )

    rows = q(
        """
        SELECT *
        FROM employees
        WHERE username <> ?
        AND username <> ?
        ORDER BY id DESC
        """,
        (
            "admin",
            ADMIN_EMAIL
        )
    )

    form = """
    <div class="form">

        <form method="post">

            <input
                name="name"
                placeholder="اسم الموظف"
                required
            >

            <input
                name="department"
                placeholder="الإدارة / القطاع"
            >

            <input
                name="job"
                placeholder="المسمى الوظيفي"
            >

            <input
                name="phone"
                placeholder="رقم الهاتف"
            >

            <input
                name="username"
                type="email"
                placeholder="البريد الإلكتروني / اسم المستخدم"
                required
            >

            <input
                name="password"
                type="password"
                placeholder="كلمة المرور"
                required
            >

            <button type="submit">
                إضافة الموظف وإنشاء الحساب
            </button>

        </form>

    </div>
    """

    table = """
    <table>

        <tr>

            <th>
                الاسم
            </th>

            <th>
                الإدارة
            </th>

            <th>
                المسمى
            </th>

            <th>
                اسم المستخدم
            </th>

            <th>
                الإجراء
            </th>

        </tr>
    """

    if rows:

        for row in rows:

            table += f"""
            <tr>

                <td>
                    {row["name"]}
                </td>

                <td>
                    {row["department"] or ""}
                </td>

                <td>
                    {row["job"] or ""}
                </td>

                <td>
                    {row["username"] or ""}
                </td>

                <td>

                    <form
                        method="post"
                        action="/employees/delete/{row["id"]}"
                        onsubmit="return confirm('هل أنت متأكد من حذف هذا الموظف؟ سيتم حذف حسابه وسجلاته المرتبطة.');"
                        style="margin:0"
                    >

                        <button
                            type="submit"
                            style="background:#b42318"
                        >
                            حذف
                        </button>

                    </form>

                </td>

            </tr>
            """

    else:

        table += """
        <tr>

            <td colspan="5">
                لا يوجد موظفون مسجلون حالياً.
            </td>

        </tr>
        """

    table += "</table>"

    return page(
        "الموظفون",
        form + table
    )


# ============================================================
# حذف موظف
# ============================================================

@app.route(
    "/employees/delete/<int:employee_id>",
    methods=["POST"]
)
@admin_required
def delete_employee(employee_id):

    employee = q(
        """
        SELECT id, name, username
        FROM employees
        WHERE id=?
        """,
        (employee_id,),
        one=True
    )

    if not employee:

        flash(
            "الموظف المطلوب حذفه غير موجود."
        )

        return redirect(
            url_for("employees")
        )

    if employee["username"] in (
        "admin",
        ADMIN_EMAIL
    ):

        flash(
            "لا يمكن حذف حساب مدير النظام."
        )

        return redirect(
            url_for("employees")
        )

    connection, is_postgres = conn()

    cursor = None

    try:

        cursor = connection.cursor()

        cursor.execute(
            """
            DELETE FROM attendance
            WHERE employee_id=%s
            """,
            (employee_id,)
        )

        cursor.execute(
            """
            DELETE FROM training_needs
            WHERE employee_id=%s
            """,
            (employee_id,)
        )

        cursor.execute(
            """
            DELETE FROM course_registrations
            WHERE employee_id=%s
            """,
            (employee_id,)
        )

        cursor.execute(
            """
            DELETE FROM employees
            WHERE id=%s
            """,
            (employee_id,)
        )

        connection.commit()

        flash(
            f"تم حذف الموظف {employee['name']} وحسابه بنجاح."
        )

    except Exception:

        connection.rollback()

        flash(
            "تعذر حذف الموظف. لم يتم إجراء الحذف."
        )

    finally:

        if cursor:
            cursor.close()

        connection.close()

    return redirect(
        url_for("employees")
    )


# ============================================================
# إشعارات الهاتف
# ============================================================

@app.route("/push/public-key")
@emp_required
def push_public_key():
    config = _get_vapid_config()

    return jsonify({
        "public_key": config["public_key"]
    })


def _send_push_to_admin(title, body, url="/employee-messages", event_key=None):
    admin_id = session.get("employee_id")
    if not admin_id:
        row = q(
            "SELECT id FROM employees WHERE username=?",
            (ADMIN_EMAIL,),
            one=True
        )
        admin_id = row["id"] if row else None

    if not admin_id:
        return 0

    rows = q(
        """
        SELECT *
        FROM push_subscriptions
        WHERE employee_id=?
        ORDER BY id
        """,
        (admin_id,)
    )

    sent = 0
    for row in rows:
        subscription = {
            "endpoint": row["endpoint"],
            "keys": {
                "p256dh": row["p256dh"],
                "auth": row["auth"]
            }
        }
        try:
            _send_push(
                subscription,
                {"title": title, "body": body, "url": url}
            )
            sent += 1
        except WebPushException as error:
            status_code = getattr(error, "status_code", None)
            if status_code in (404, 410):
                q("DELETE FROM push_subscriptions WHERE id=?", (row["id"],), commit=True)
            else:
                app.logger.exception("Admin push notification error")
        except Exception:
            app.logger.exception("Admin push notification error")

    return sent


@app.route("/push/subscribe", methods=["POST"])
def push_subscribe():
    # Return JSON for API calls instead of redirecting fetch() to the login page.
    if session.get("role") not in ("employee", "admin") or not session.get("employee_id"):
        return jsonify({
            "ok": False,
            "message": "انتهت الجلسة. سجّل الدخول مجدداً."
        }), 401

    try:
        payload = request.get_json(silent=True) or {}

        endpoint = str(payload.get("endpoint", "")).strip()
        keys = payload.get("keys") or {}
        p256dh = str(keys.get("p256dh", "")).strip()
        auth = str(keys.get("auth", "")).strip()

        if not endpoint or not p256dh or not auth:
            return jsonify({
                "ok": False,
                "message": "بيانات الاشتراك غير مكتملة من المتصفح."
            }), 400

        now = datetime.now().strftime("%Y-%m-%d %H:%M")

        q(
            """
            INSERT INTO push_subscriptions(
                employee_id, endpoint, p256dh, auth, created_at, updated_at
            )
            VALUES(?, ?, ?, ?, ?, ?)
            ON CONFLICT(endpoint)
            DO UPDATE SET
                employee_id=EXCLUDED.employee_id,
                p256dh=EXCLUDED.p256dh,
                auth=EXCLUDED.auth,
                updated_at=EXCLUDED.updated_at
            """,
            (
                session.get("employee_id"),
                endpoint,
                p256dh,
                auth,
                now,
                now
            ),
            commit=True
        )

        return jsonify({"ok": True})

    except Exception as error:
        app.logger.exception("Failed to save push subscription")
        return jsonify({
            "ok": False,
            "message": "تعذر حفظ الاشتراك في قاعدة البيانات: " + str(error)[:300]
        }), 500


@app.route("/push/test", methods=["GET"])
@emp_required
def push_test():
    employee_id = session.get("employee_id")

    if webpush is None:
        return jsonify({
            "ok": False,
            "message": "مكتبة إرسال الإشعارات غير محمّلة على الخادم. تحقق من تثبيت pywebpush."
        }), 500

    try:
        rows = q(
            """
            SELECT id, endpoint, p256dh, auth
            FROM push_subscriptions
            WHERE employee_id=?
            ORDER BY id DESC
            """,
            (employee_id,)
        )

        if not rows:
            return jsonify({
                "ok": False,
                "message": "لا يوجد اشتراك إشعارات محفوظ لهذا الموظف. أعد تفعيل الإشعارات من بوابة الموظف."
            }), 400

        config = _get_vapid_config()
        from py_vapid import Vapid
        vapid_key = Vapid.from_pem(config["private_key"].encode("utf-8"))
        subscription = {
            "endpoint": rows[0]["endpoint"],
            "keys": {
                "p256dh": rows[0]["p256dh"],
                "auth": rows[0]["auth"]
            }
        }

        webpush(
            subscription_info=subscription,
            data=json.dumps({
                "title": "اختبار إشعارات نظام التدريب",
                "body": "نجح الاتصال: هذه رسالة اختبار للتأكد من وصول إشعارات التطبيق.",
                "url": "/employee"
            }, ensure_ascii=False),
            vapid_private_key=vapid_key,
            vapid_claims={"sub": config["subscriber"]},
            ttl=86400
        )

        return jsonify({
            "ok": True,
            "message": "تم إرسال إشعار الاختبار إلى خدمة الإشعارات."
        })

    except WebPushException as error:
        app.logger.exception("Push test WebPushException")
        status_code = getattr(error, "status_code", None)
        return jsonify({
            "ok": False,
            "message": "رفض مزود الإشعارات الطلب. HTTP " + str(status_code or "غير معروف") + ". راجع إعدادات VAPID واشتراك الجهاز."
        }), 502

    except Exception:
        app.logger.exception("Push test failed")
        return jsonify({
            "ok": False,
            "message": "حدث خطأ في إعداد إرسال الإشعار. راجع سجلات Render لمعرفة التفاصيل."
        }), 500


@app.route("/push/unsubscribe", methods=["POST"])
@emp_required
def push_unsubscribe():
    payload = request.get_json(
        silent=True
    ) or {}

    endpoint = str(
        payload.get("endpoint", "")
    ).strip()

    if endpoint:
        q(
            """
            DELETE FROM push_subscriptions
            WHERE endpoint=?
              AND employee_id=?
            """,
            (
                endpoint,
                session.get("employee_id")
            ),
            commit=True
        )

    return jsonify({
        "ok": True
    })


# ============================================================
# إدارة الدورات
# ============================================================

@app.route(
    "/courses",
    methods=["GET", "POST"]
)
@admin_required
def courses():

    if request.method == "POST":

        title = request.form.get(
            "title",
            ""
        ).strip()

        trainer = request.form.get(
            "trainer",
            ""
        ).strip()

        start_date = request.form.get(
            "start",
            ""
        ).strip()

        end_date = request.form.get(
            "end",
            ""
        ).strip()

        place = request.form.get(
            "place",
            ""
        ).strip()

        seats_value = request.form.get(
            "seats",
            "0"
        ).strip()

        try:

            seats = (
                int(seats_value)
                if seats_value
                else 0
            )

        except ValueError:

            seats = 0

        if not title:

            flash(
                "يرجى إدخال اسم الدورة"
            )

        else:

            q(
                """
                INSERT INTO courses(
                    title,
                    trainer,
                    start_date,
                    end_date,
                    place,
                    seats
                )
                VALUES(
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    title,
                    trainer,
                    start_date,
                    end_date,
                    place,
                    seats
                ),
                commit=True
            )

            notification_body = (
                f"تم توفير دورة تدريبية جديدة: {title}."
                f" المدرب: {trainer or 'غير محدد'}."
                f" التاريخ: {start_date or 'غير محدد'}"
                f" إلى {end_date or 'غير محدد'}."
                f" المكان: {place or 'غير محدد'}."
                f" عدد المقاعد: {seats}."
            )

            q(
                """
                INSERT INTO notifications(
                    title,
                    body,
                    created_at
                )
                VALUES(
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    "📢 دورة تدريبية جديدة",
                    notification_body,
                    datetime.now().strftime(
                        "%Y-%m-%d %H:%M"
                    )
                ),
                commit=True
            )

            new_course = q(
                """
                SELECT id
                FROM courses
                WHERE title=? AND start_date=?
                ORDER BY id DESC
                LIMIT 1
                """,
                (
                    title,
                    start_date
                ),
                one=True
            )

            if new_course:
                _send_push_to_all(
                    "📚 دورة تدريبية جديدة",
                    notification_body,
                    "/employee#available-courses",
                    f"course:{new_course['id']}"
                )

            flash(
                "تمت إضافة الدورة وإشعار الموظفين بوجود دورة تدريبية جديدة."
            )

        return redirect(
            url_for("courses")
        )

    rows = q(
        """
        SELECT
            c.*,
            (
                SELECT COUNT(*)
                FROM course_registrations cr
                WHERE cr.course_id=c.id
                AND cr.status='approved'
            ) AS registered_count,
            (
                SELECT COUNT(*)
                FROM course_registrations cr_pending
                WHERE cr_pending.course_id=c.id
                AND cr_pending.status='pending'
            ) AS pending_count
        FROM courses c
        ORDER BY c.id DESC
        """
    )

    form = """
    <div class="form">

        <h3>
            إضافة دورة تدريبية جديدة
        </h3>

        <form method="post">

            <input
                name="title"
                placeholder="اسم الدورة"
                required
            >

            <input
                name="trainer"
                placeholder="المدرب"
            >

            <label>
                تاريخ بداية الدورة
            </label>

            <input
                type="date"
                name="start"
            >

            <label>
                تاريخ نهاية الدورة
            </label>

            <input
                type="date"
                name="end"
            >

            <input
                name="place"
                placeholder="مكان التدريب"
            >

            <input
                type="number"
                name="seats"
                placeholder="عدد المقاعد"
                min="0"
            >

            <button type="submit">
                ➕ إضافة دورة
            </button>

        </form>

    </div>
    """

    table = """
    <div class="card">

        <h3>
            الدورات التدريبية المضافة
        </h3>

        <table>

            <tr>
                <th>الدورة</th>
                <th>المدرب</th>
                <th>البداية</th>
                <th>النهاية</th>
                <th>المكان</th>
                <th>المقاعد</th>
                <th>المسجلون</th>
                <th>الإجراءات</th>
            </tr>
    """

    if rows:

        for row in rows:

            table += f"""
            <tr>

                <td>
                    {row["title"]}
                </td>

                <td>
                    {row["trainer"] or ""}
                </td>

                <td>
                    {row["start_date"] or ""}
                </td>

                <td>
                    {row["end_date"] or ""}
                </td>

                <td>
                    {row["place"] or ""}
                </td>

                <td>
                    {row["seats"] or 0}
                </td>

                <td>
                    {row["registered_count"] or 0}
                    <br>
                    <small style="color:#9a6700;">
                        ⏳ طلبات معلقة: {row["pending_count"] or 0}
                    </small>
                </td>

                <td>

                    <div
                        style="
                            display:flex;
                            gap:8px;
                            flex-wrap:wrap;
                        "
                    >

                        <a
                            class="btn"
                            href="/courses/registrations/{row["id"]}"
                            style="
                                background:#2f6f3e;
                                white-space:nowrap;
                            "
                        >
                            👥 المسجلون
                        </a>

                        <a
                            class="btn"
                            href="/courses/edit/{row["id"]}"
                            style="
                                background:#123b5d;
                                white-space:nowrap;
                            "
                        >
                            ✏️ تعديل
                        </a>

                        <form
                            method="post"
                            action="/courses/delete/{row["id"]}"
                            onsubmit="return confirm('هل أنت متأكد من حذف هذه الدورة؟ سيتم حذف سجلات الحضور المرتبطة بها أيضاً.');"
                            style="margin:0"
                        >

                            <button
                                type="submit"
                                style="
                                    background:#b42318;
                                    white-space:nowrap;
                                "
                            >
                                🗑️ حذف
                            </button>

                        </form>

                    </div>

                </td>

            </tr>
            """

    else:

        table += """
        <tr>

            <td colspan="8">
                لا توجد دورات مسجلة حالياً.
            </td>

        </tr>
        """

    table += """
        </table>

    </div>
    """

    return page(
        "الدورات التدريبية",
        form + table
    )


# ============================================================
# تعديل بيانات الدورة
# ============================================================

@app.route(
    "/courses/edit/<int:course_id>",
    methods=["GET", "POST"]
)
@admin_required
def edit_course(course_id):

    course = q(
        """
        SELECT *
        FROM courses
        WHERE id=?
        """,
        (course_id,),
        one=True
    )

    if not course:

        flash(
            "الدورة المطلوبة غير موجودة."
        )

        return redirect(
            url_for("courses")
        )

    if request.method == "POST":

        title = request.form.get(
            "title",
            ""
        ).strip()

        trainer = request.form.get(
            "trainer",
            ""
        ).strip()

        start_date = request.form.get(
            "start",
            ""
        ).strip()

        end_date = request.form.get(
            "end",
            ""
        ).strip()

        place = request.form.get(
            "place",
            ""
        ).strip()

        seats_value = request.form.get(
            "seats",
            "0"
        ).strip()

        try:

            seats = (
                int(seats_value)
                if seats_value
                else 0
            )

        except ValueError:

            seats = 0

        if not title:

            flash(
                "يرجى إدخال اسم الدورة."
            )

            return redirect(
                url_for(
                    "edit_course",
                    course_id=course_id
                )
            )

        q(
            """
            UPDATE courses
            SET
                title=?,
                trainer=?,
                start_date=?,
                end_date=?,
                place=?,
                seats=?
            WHERE id=?
            """,
            (
                title,
                trainer,
                start_date,
                end_date,
                place,
                seats,
                course_id
            ),
            commit=True
        )

        flash(
            "تم تعديل بيانات الدورة بنجاح."
        )

        return redirect(
            url_for("courses")
        )

    body = f"""
    <div class="form">

        <h3>
            ✏️ تعديل بيانات الدورة
        </h3>

        <form method="post">

            <label>
                اسم الدورة
            </label>

            <input
                name="title"
                value="{course["title"] or ""}"
                required
            >

            <label>
                المدرب
            </label>

            <input
                name="trainer"
                value="{course["trainer"] or ""}"
            >

            <label>
                تاريخ بداية الدورة
            </label>

            <input
                type="date"
                name="start"
                value="{course["start_date"] or ""}"
            >

            <label>
                تاريخ نهاية الدورة
            </label>

            <input
                type="date"
                name="end"
                value="{course["end_date"] or ""}"
            >

            <label>
                مكان التدريب
            </label>

            <input
                name="place"
                value="{course["place"] or ""}"
            >

            <label>
                عدد المقاعد
            </label>

            <input
                type="number"
                name="seats"
                min="0"
                value="{course["seats"] or 0}"
            >

            <button type="submit">
                💾 حفظ التعديلات
            </button>

            <a
                class="btn"
                href="/courses"
                style="
                    background:#666;
                    margin-right:8px;
                "
            >
                ↩️ إلغاء
            </a>

        </form>

    </div>
    """

    return page(
        "تعديل بيانات الدورة",
        body
    )


# ============================================================
# حذف دورة تدريبية
# ============================================================

@app.route(
    "/courses/delete/<int:course_id>",
    methods=["POST"]
)
@admin_required
def delete_course(course_id):

    course = q(
        """
        SELECT id, title
        FROM courses
        WHERE id=?
        """,
        (course_id,),
        one=True
    )

    if not course:

        flash(
            "الدورة المطلوب حذفها غير موجودة."
        )

        return redirect(
            url_for("courses")
        )

    connection, is_postgres = conn()

    cursor = None

    try:

        cursor = connection.cursor()

        # حذف تسجيلات الموظفين المرتبطة بالدورة
        cursor.execute(
            """
            DELETE FROM course_registrations
            WHERE course_id=%s
            """,
            (course_id,)
        )

        # حذف سجلات الحضور المرتبطة بالدورة
        cursor.execute(
            """
            DELETE FROM attendance
            WHERE course_id=%s
            """,
            (course_id,)
        )

        # حذف حافظة حضور الدورة المرتبطة بها
        cursor.execute(
            """
            DELETE FROM course_attendance
            WHERE course_id=%s
            """,
            (course_id,)
        )

        # حذف الدورة
        cursor.execute(
            """
            DELETE FROM courses
            WHERE id=%s
            """,
            (course_id,)
        )

        connection.commit()

        flash(
            f"تم حذف دورة «{course['title']}» بنجاح."
        )

    except Exception:

        connection.rollback()

        flash(
            "تعذر حذف الدورة. لم يتم إجراء الحذف."
        )

    finally:

        if cursor:
            cursor.close()

        connection.close()

    return redirect(
        url_for("courses")
    )


# ============================================================
# عرض طلبات الموظفين المسجلين في الدورة
# ============================================================

@app.route(
    "/courses/registrations/<int:course_id>"
)
@admin_required
def course_registrations(course_id):

    course = q(
        """
        SELECT *
        FROM courses
        WHERE id=?
        """,
        (course_id,),
        one=True
    )

    if not course:

        flash(
            "الدورة المطلوبة غير موجودة."
        )

        return redirect(
            url_for("courses")
        )

    rows = q(
        """
        SELECT
            cr.id,
            cr.registered_at,
            cr.status,
            e.name,
            e.department,
            e.job,
            e.phone,
            e.username
        FROM course_registrations cr
        JOIN employees e
            ON e.id=cr.employee_id
        WHERE cr.course_id=?
        ORDER BY
            CASE
                WHEN cr.status='pending' THEN 0
                WHEN cr.status='approved' THEN 1
                ELSE 2
            END,
            cr.id DESC
        """,
        (course_id,)
    )

    approved_count = sum(
        1 for row in rows
        if row["status"] == "approved"
    )

    pending_count = sum(
        1 for row in rows
        if row["status"] == "pending"
    )

    rejected_count = sum(
        1 for row in rows
        if row["status"] == "rejected"
    )

    table = """
    <div class="card">

        <h3>
            👥 طلبات التسجيل في الدورة
        </h3>

        <p>
            الدورة: <strong>COURSE_TITLE</strong>
        </p>

        <p>
            المقاعد المحددة: <strong>COURSE_SEATS</strong>
            &nbsp; | &nbsp;
            تمت الموافقة: <strong>APPROVED_COUNT</strong>
            &nbsp; | &nbsp;
            بانتظار الموافقة: <strong>PENDING_COUNT</strong>
            &nbsp; | &nbsp;
            مرفوض: <strong>REJECTED_COUNT</strong>
        </p>

    </div>

    <table>

        <tr>
            <th>م</th>
            <th>اسم الموظف</th>
            <th>الإدارة</th>
            <th>المسمى الوظيفي</th>
            <th>الهاتف</th>
            <th>البريد الإلكتروني</th>
            <th>تاريخ الطلب</th>
            <th>الحالة</th>
            <th>الإجراء</th>
        </tr>
    """

    if rows:

        for index, row in enumerate(rows, 1):

            status = row["status"] or "pending"

            if status == "approved":

                status_html = """
                <span style="color:#2f6f3e;font-weight:bold;">
                    ✅ تمت الموافقة
                </span>
                """

                action_html = """
                <span style="color:#2f6f3e;font-weight:bold;">
                    مسجل في الدورة
                </span>
                """

            elif status == "rejected":

                status_html = """
                <span style="color:#b42318;font-weight:bold;">
                    ❌ مرفوض
                </span>
                """

                action_html = f"""
                <form
                    method="post"
                    action="/courses/registrations/{course_id}/approve/{row["id"]}"
                    style="margin:0;"
                >
                    <button
                        type="submit"
                        style="background:#2f6f3e;white-space:nowrap;"
                    >
                        ✅ موافقة
                    </button>
                </form>
                """

            else:

                status_html = """
                <span style="color:#9a6700;font-weight:bold;">
                    ⏳ بانتظار الموافقة
                </span>
                """

                action_html = f"""
                <div
                    style="display:flex;gap:8px;flex-wrap:wrap;"
                >
                    <form
                        method="post"
                        action="/courses/registrations/{course_id}/approve/{row["id"]}"
                        style="margin:0;"
                    >
                        <button
                            type="submit"
                            style="background:#2f6f3e;white-space:nowrap;"
                        >
                            ✅ موافقة
                        </button>
                    </form>

                    <form
                        method="post"
                        action="/courses/registrations/{course_id}/reject/{row["id"]}"
                        style="margin:0;"
                        onsubmit="return confirm('هل أنت متأكد من رفض طلب تسجيل هذا الموظف؟');"
                    >
                        <button
                            type="submit"
                            style="background:#b42318;white-space:nowrap;"
                        >
                            ❌ رفض
                        </button>
                    </form>
                </div>
                """

            table += f"""
            <tr>

                <td>
                    {index}
                </td>

                <td>
                    {row["name"]}
                </td>

                <td>
                    {row["department"] or ""}
                </td>

                <td>
                    {row["job"] or ""}
                </td>

                <td>
                    {row["phone"] or ""}
                </td>

                <td>
                    {row["username"] or ""}
                </td>

                <td>
                    {row["registered_at"]}
                </td>

                <td>
                    {status_html}
                </td>

                <td>
                    {action_html}
                </td>

            </tr>
            """

    else:

        table += """
        <tr>

            <td colspan="9">
                لا توجد طلبات تسجيل في هذه الدورة حتى الآن.
            </td>

        </tr>
        """

    table += "</table>"

    course_title = course["title"] or ""
    course_seats = int(course["seats"] or 0)
    course_seats_text = (
        str(course_seats)
        if course_seats > 0
        else "غير محدد"
    )

    table = table.replace(
        "COURSE_TITLE",
        course_title
    ).replace(
        "COURSE_SEATS",
        course_seats_text
    ).replace(
        "APPROVED_COUNT",
        str(approved_count)
    ).replace(
        "PENDING_COUNT",
        str(pending_count)
    ).replace(
        "REJECTED_COUNT",
        str(rejected_count)
    )

    return page(
        "طلبات التسجيل في الدورة",
        table
        + """
        <a
            class="btn"
            href="/courses"
            style="background:#666;margin-top:15px;"
        >
            ↩️ العودة إلى الدورات
        </a>
        """
    )


# ============================================================
# الموافقة على طلب تسجيل الموظف
# ============================================================

@app.route(
    "/courses/registrations/<int:course_id>/approve/<int:registration_id>",
    methods=["POST"]
)
@admin_required
def approve_course_registration(course_id, registration_id):

    course = q(
        """
        SELECT id, title, seats
        FROM courses
        WHERE id=?
        """,
        (course_id,),
        one=True
    )

    if not course:

        flash(
            "الدورة المطلوبة غير موجودة."
        )

        return redirect(
            url_for("courses")
        )

    registration = q(
        """
        SELECT id, employee_id, status
        FROM course_registrations
        WHERE id=?
        AND course_id=?
        """,
        (registration_id, course_id),
        one=True
    )

    if not registration:

        flash(
            "طلب التسجيل المطلوب غير موجود."
        )

        return redirect(
            url_for(
                "course_registrations",
                course_id=course_id
            )
        )

    if registration["status"] == "approved":

        flash(
            "تمت الموافقة على هذا الطلب مسبقاً."
        )

        return redirect(
            url_for(
                "course_registrations",
                course_id=course_id
            )
        )

    seats = int(course["seats"] or 0)

    if seats > 0:

        count_row = q(
            """
            SELECT COUNT(*) AS total
            FROM course_registrations
            WHERE course_id=?
            AND status='approved'
            """,
            (course_id,),
            one=True
        )

        approved_count = int(
            count_row["total"] or 0
        )

        if approved_count >= seats:

            flash(
                "لا يمكن الموافقة على الطلب لأن عدد المقاعد المحددة للدورة مكتمل بالفعل."
            )

            return redirect(
                url_for(
                    "course_registrations",
                    course_id=course_id
                )
            )

    q(
        """
        UPDATE course_registrations
        SET status='approved'
        WHERE id=?
        AND course_id=?
        """,
        (registration_id, course_id),
        commit=True
    )

    # إنشاء التقييم القبلي والبعدي مباشرة عند اعتماد التسجيل
    # حتى يظهر للموظف تلقائياً في بوابته دون الحاجة لزيارة صفحة التقييم أولاً.
    q(
        """
        INSERT INTO training_evaluations(
            employee_id,
            course_id
        )
        VALUES(?, ?)
        ON CONFLICT(employee_id, course_id) DO NOTHING
        """,
        (
            registration["employee_id"],
            course_id
        ),
        commit=True
    )

    flash(
        "تمت الموافقة على طلب تسجيل الموظف بنجاح."
    )

    return redirect(
        url_for(
            "course_registrations",
            course_id=course_id
        )
    )


# ============================================================
# رفض طلب تسجيل الموظف
# ============================================================

@app.route(
    "/courses/registrations/<int:course_id>/reject/<int:registration_id>",
    methods=["POST"]
)
@admin_required
def reject_course_registration(course_id, registration_id):

    registration = q(
        """
        SELECT id, status
        FROM course_registrations
        WHERE id=?
        AND course_id=?
        """,
        (registration_id, course_id),
        one=True
    )

    if not registration:

        flash(
            "طلب التسجيل المطلوب غير موجود."
        )

        return redirect(
            url_for(
                "course_registrations",
                course_id=course_id
            )
        )

    q(
        """
        UPDATE course_registrations
        SET status='rejected'
        WHERE id=?
        AND course_id=?
        """,
        (registration_id, course_id),
        commit=True
    )

    flash(
        "تم رفض طلب تسجيل الموظف."
    )

    return redirect(
        url_for(
            "course_registrations",
            course_id=course_id
        )
    )


# ============================================================
# طلب تسجيل الموظف في الدورة
# ============================================================

@app.route(
    "/courses/register/<int:course_id>",
    methods=["POST"]
)
@emp_required
def register_course(course_id):

    employee_id = session.get("employee_id")

    course = q(
        """
        SELECT *
        FROM courses
        WHERE id=?
        """,
        (course_id,),
        one=True
    )

    if not course:

        flash(
            "الدورة المطلوبة غير موجودة."
        )

        return redirect(
            url_for("employee_portal")
        )

    existing = q(
        """
        SELECT id, status
        FROM course_registrations
        WHERE employee_id=?
        AND course_id=?
        """,
        (employee_id, course_id),
        one=True
    )

    if existing:

        if existing["status"] == "approved":

            flash(
                "تمت الموافقة على تسجيلك في هذه الدورة بالفعل."
            )

        elif existing["status"] == "pending":

            flash(
                "تم إرسال طلب التسجيل مسبقاً، وهو بانتظار موافقة المدير."
            )

        else:

            # السماح للموظف بإعادة تقديم الطلب بعد الرفض
            q(
                """
                UPDATE course_registrations
                SET status='pending', registered_at=?
                WHERE id=?
                """,
                (
                    datetime.now().strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                    existing["id"]
                ),
                commit=True
            )

            flash(
                f"تمت إعادة إرسال طلب التسجيل في دورة «{course['title']}»، وهو بانتظار موافقة المدير."
            )

        return redirect(
            url_for("employee_portal")
        )

    seats = int(course["seats"] or 0)

    if seats > 0:

        count_row = q(
            """
            SELECT COUNT(*) AS total
            FROM course_registrations
            WHERE course_id=?
            AND status='approved'
            """,
            (course_id,),
            one=True
        )

        approved_count = int(
            count_row["total"] or 0
        )

        if approved_count >= seats:

            flash(
                "عذراً، اكتمل عدد الدورة المحدد. نتمنى لك التوفيق في دورة أخرى."
            )

            return redirect(
                url_for("employee_portal")
            )

    try:

        q(
            """
            INSERT INTO course_registrations(
                employee_id,
                course_id,
                registered_at,
                status
            )
            VALUES(
                ?,
                ?,
                ?,
                'pending'
            )
            """,
            (
                employee_id,
                course_id,
                datetime.now().strftime(
                    "%Y-%m-%d %H:%M"
                )
            ),
            commit=True
        )

        flash(
            f"تم إرسال طلب التسجيل في دورة «{course['title']}» إلى المدير للموافقة."
        )

    except Exception:

        flash(
            "تعذر إرسال طلب التسجيل. ربما تم التسجيل فيها مسبقاً."
        )

    return redirect(
        url_for("employee_portal")
    )


# ============================================================
# إلغاء تسجيل الموظف من الدورة
# ============================================================

@app.route(
    "/courses/unregister/<int:course_id>",
    methods=["POST"]
)
@emp_required
def unregister_course(course_id):

    employee_id = session.get("employee_id")

    course = q(
        """
        SELECT id, title
        FROM courses
        WHERE id=?
        """,
        (course_id,),
        one=True
    )

    if not course:

        flash(
            "الدورة المطلوبة غير موجودة."
        )

        return redirect(
            url_for("employee_portal")
        )

    existing = q(
        """
        SELECT id
        FROM course_registrations
        WHERE employee_id=?
        AND course_id=?
        """,
        (employee_id, course_id),
        one=True
    )

    if not existing:

        flash(
            "أنت غير مسجل في هذه الدورة."
        )

        return redirect(
            url_for("employee_portal")
        )

    q(
        """
        DELETE FROM course_registrations
        WHERE employee_id=?
        AND course_id=?
        """,
        (employee_id, course_id),
        commit=True
    )

    flash(
        f"تم إلغاء تسجيلك من دورة «{course['title']}»."
    )

    return redirect(
        url_for("employee_portal")
    )


# ============================================================
# الحضور والغياب
# ============================================================

@app.route(
    "/attendance",
    methods=["GET", "POST"]
)
@admin_required
def attendance():

    if request.method == "POST":

        employee_id = request.form.get(
            "employee_id",
            ""
        )

        course_id = request.form.get(
            "course_id",
            ""
        )

        status = request.form.get(
            "status",
            "حاضر"
        )

        if not employee_id or not course_id:

            flash(
                "يرجى اختيار الموظف والدورة"
            )

        else:

            q(
                """
                INSERT INTO attendance(
                    employee_id,
                    course_id,
                    status,
                    date
                )
                VALUES(
                    ?,
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    employee_id,
                    course_id,
                    status,
                    datetime.now().strftime(
                        "%Y-%m-%d"
                    )
                ),
                commit=True
            )

            flash(
                "تم تسجيل الحضور"
            )

    employees_rows = q(
        """
        SELECT id, name
        FROM employees
        WHERE username <> ?
        AND username <> ?
        ORDER BY name
        """,
        (
            "admin",
            ADMIN_EMAIL
        )
    )

    course_rows = q(
        """
        SELECT id, title
        FROM courses
        ORDER BY title
        """
    )

    attendance_rows = q(
        """
        SELECT
            a.*,
            e.name AS employee,
            c.title AS course
        FROM attendance a
        JOIN employees e
            ON e.id = a.employee_id
        JOIN courses c
            ON c.id = a.course_id
        ORDER BY a.id DESC
        """
    )

    employee_options = ""

    for employee in employees_rows:

        employee_options += f"""
        <option value="{employee["id"]}">
            {employee["name"]}
        </option>
        """

    course_options = ""

    for course in course_rows:

        course_options += f"""
        <option value="{course["id"]}">
            {course["title"]}
        </option>
        """

    form = f"""
    <div class="form">

        <form method="post">

            <select
                name="employee_id"
                required
            >

                <option value="">
                    اختر الموظف
                </option>

                {employee_options}

            </select>

            <select
                name="course_id"
                required
            >

                <option value="">
                    اختر الدورة
                </option>

                {course_options}

            </select>

            <select name="status">

                <option value="حاضر">
                    حاضر
                </option>

                <option value="غائب">
                    غائب
                </option>

            </select>

            <button type="submit">
                تسجيل
            </button>

        </form>

    </div>
    """

    table = """
    <table>

        <tr>
            <th>الموظف</th>
            <th>الدورة</th>
            <th>الحالة</th>
            <th>التاريخ</th>
            <th>إجراء</th>
        </tr>
    """

    if attendance_rows:

        for row in attendance_rows:

            table += f"""
            <tr>

                <td>
                    {row["employee"]}
                </td>

                <td>
                    {row["course"]}
                </td>

                <td>
                    {row["status"]}
                </td>

                <td>
                    {row["date"]}
                </td>
            </tr>
            """

    else:

        table += """
        <tr>

            <td colspan="4">
                لا توجد سجلات حضور حالياً.
            </td>

        </tr>
        """

    table += "</table>"

    attendance_links = """
    <div class="card">
        <h3>📋 حافظة حضور الدورة</h3>
        <p>متابعة حضور الموظفين اليومي، تأكيد الحضور من مدير التطبيق، ثم اعتماد الحافظة نهائياً لدى مدير النظام.</p>
        <a class="btn" href="/attendance/manager" style="background:#2f6f3e;">تأكيد حضور الموظفين</a>
        <a class="btn" href="/attendance/final" style="background:#123b5d;">الحافظة النهائية لمدير النظام</a>
    </div>
    """

    return page(
        "الحضور والغياب",
        attendance_links + form + table
    )



# ============================================================
# حافظة حضور الدورة لدى الموظف
# ============================================================

@app.route("/employee/course-attendance", methods=["GET", "POST"])
@emp_required
def employee_course_attendance():

    employee_id = session.get("employee_id")
    today = date.today()
    today_text = today.strftime("%Y-%m-%d")

    employee = q(
        "SELECT * FROM employees WHERE id=?",
        (employee_id,),
        one=True
    )

    if not employee:
        session.clear()
        return redirect(url_for("employee_login"))

    if request.method == "POST":
        course_id = request.form.get("course_id", "").strip()
        course = q(
            "SELECT * FROM courses WHERE id=?",
            (course_id,),
            one=True
        )

        if not course:
            flash("الدورة المطلوبة غير موجودة.")
            return redirect(url_for("employee_course_attendance"))

        registration = q(
            """
            SELECT id FROM course_registrations
            WHERE employee_id=? AND course_id=? AND status='approved'
            """,
            (employee_id, course_id),
            one=True
        )

        if not registration:
            flash("لا يمكنك تسجيل الحضور في دورة لم تتم الموافقة على تسجيلك فيها.")
            return redirect(url_for("employee_course_attendance"))

        start_date = _parse_course_date(course["start_date"])
        end_date = _parse_course_date(course["end_date"])

        if start_date and today < start_date:
            flash("لم يبدأ موعد الدورة بعد، وسيظهر تسجيل الحضور من أول يوم في الدورة.")
            return redirect(url_for("employee_course_attendance"))

        if end_date and today > end_date:
            flash("انتهت فترة تسجيل الحضور لهذه الدورة.")
            return redirect(url_for("employee_course_attendance"))

        existing = q(
            """
            SELECT id FROM course_attendance
            WHERE employee_id=? AND course_id=? AND attendance_date=?
            """,
            (employee_id, course_id, today_text),
            one=True
        )

        if existing:
            flash("تم تسجيل حضورك لهذا اليوم مسبقاً، وتم إرسال السجل إلى مدير التطبيق للتأكيد.")
            return redirect(url_for("employee_course_attendance"))

        q(
            """
            INSERT INTO course_attendance(
                employee_id, course_id, attendance_date, employee_status, employee_marked_at
            )
            VALUES(?, ?, ?, 'حاضر', ?)
            """,
            (
                employee_id,
                course_id,
                today_text,
                datetime.now().strftime("%Y-%m-%d %H:%M")
            ),
            commit=True
        )

        flash("تم تسجيل حضورك لهذا اليوم وإرسال حافظة الحضور إلى مدير التطبيق للتأكيد.")
        return redirect(url_for("employee_course_attendance"))

    rows = q(
        """
        SELECT
            c.id AS course_id,
            c.title,
            c.start_date,
            c.end_date,
            ca.id AS attendance_id,
            ca.attendance_date,
            ca.employee_status,
            ca.employee_marked_at,
            ca.manager_status,
            ca.manager_confirmed_at,
            ca.system_finalized_at
        FROM courses c
        JOIN course_registrations cr
            ON cr.course_id=c.id
            AND cr.employee_id=?
            AND cr.status='approved'
        LEFT JOIN course_attendance ca
            ON ca.course_id=c.id
            AND ca.employee_id=?
            AND ca.attendance_date=?
        ORDER BY c.id DESC
        """,
        (employee_id, employee_id, today_text)
    )

    history = q(
        """
        SELECT
            ca.*,
            c.title AS course_title
        FROM course_attendance ca
        JOIN courses c ON c.id=ca.course_id
        WHERE ca.employee_id=?
        ORDER BY ca.attendance_date DESC, ca.id DESC
        """,
        (employee_id,)
    )

    html = """
    <div class="card">
        <h2>📋 حافظة حضور الدورة</h2>
        <p>من أول يوم في الدورة يدخل الموظف إلى هذه الحافظة ويسجل «حاضر» عن حضوره في ذلك اليوم. بعد ذلك يصل السجل إلى مدير التطبيق لتأكيد الحضور بنعم أو لا، ثم يظهر في الحافظة النهائية لدى مدير النظام.</p>
    </div>
    """

    if not rows:
        html += '<div class="empty">لا توجد حالياً دورات تمت الموافقة على تسجيلك فيها.</div>'
    else:
        for row in rows:
            start_date = _parse_course_date(row["start_date"])
            end_date = _parse_course_date(row["end_date"])
            can_mark = (not start_date or today >= start_date) and (not end_date or today <= end_date)

            if row["attendance_id"]:
                status_text = "✅ تم تسجيل حاضر اليوم، بانتظار تأكيد مدير التطبيق."
                if row["manager_status"] == "نعم":
                    status_text = "✅ تم تأكيد الحضور من مدير التطبيق: حاضر."
                elif row["manager_status"] == "لا":
                    status_text = "❌ تم تأكيد الحالة من مدير التطبيق: غائب."
                if row["system_finalized_at"]:
                    status_text += "<br>📌 تم اعتماد السجل نهائياً لدى مدير النظام."

                action = f'''<div class="alert" style="background:#eaf0f5;border-right:6px solid #123b5d;">{status_text}</div>'''
            elif can_mark:
                action = f'''
                <form method="post">
                    <input type="hidden" name="course_id" value="{row["course_id"]}">
                    <button type="submit" style="background:#2f6f3e;">حاضر - تسجيل حضور اليوم</button>
                </form>
                '''
            elif start_date and today < start_date:
                action = f'<div class="alert">تبدأ الدورة بتاريخ {row["start_date"]}، وسيظهر زر تسجيل الحضور من أول يوم.</div>'
            else:
                action = '<div class="alert">انتهت فترة تسجيل الحضور لهذه الدورة.</div>'

            html += f'''
            <div class="card">
                <h3>📚 {row["title"]}</h3>
                <p><strong>تاريخ البداية:</strong> {row["start_date"] or "غير محدد"}<br>
                <strong>تاريخ النهاية:</strong> {row["end_date"] or "غير محدد"}</p>
                {action}
            </div>
            '''

    html += '''
    <div class="card">
        <h3>سجل حافظة حضوري</h3>
        <table>
            <tr>
                <th>الدورة</th>
                <th>التاريخ</th>
                <th>تسجيل الموظف</th>
                <th>تأكيد مدير التطبيق</th>
                <th>الاعتماد النهائي</th>
            </tr>
    '''

    if history:
        for row in history:
            manager_status = row["manager_status"] or "بانتظار التأكيد"
            final_status = "معتمد نهائياً" if row["system_finalized_at"] else "غير معتمد نهائياً"
            html += f'''
            <tr>
                <td>{row["course_title"]}</td>
                <td>{row["attendance_date"]}</td>
                <td>{row["employee_status"]}</td>
                <td>{manager_status}</td>
                <td>{final_status}</td>
            </tr>
            '''
    else:
        html += '<tr><td colspan="5">لا توجد سجلات حضور حتى الآن.</td></tr>'

    html += '</table></div>'

    return page("حافظة حضور الدورة", html)


# ============================================================
# تأكيد حافظة الحضور لدى مدير التطبيق
# ============================================================

def _course_day_list(course):

    start_date = _parse_course_date(course["start_date"])
    end_date = _parse_course_date(course["end_date"])

    if not start_date:
        start_date = date.today()

    if not end_date or end_date < start_date:
        end_date = start_date

    days = []
    current = start_date

    while current <= end_date:
        days.append(current.strftime("%Y-%m-%d"))
        current = current.fromordinal(current.toordinal() + 1)

    return days


@app.route("/attendance/manager", methods=["GET", "POST"])
@admin_required
def attendance_manager():

    selected_course_id = request.args.get("course_id", "").strip()
    selected_date_query = request.args.get("attendance_date", "").strip()

    if request.method == "POST":
        employee_id = request.form.get("employee_id", "").strip()
        course_id = request.form.get("course_id", "").strip()
        attendance_date = request.form.get("attendance_date", "").strip()
        manager_status = request.form.get("manager_status", "").strip()
        return_course_id = request.form.get("return_course_id", course_id).strip()
        return_date = request.form.get("return_date", attendance_date).strip()

        if manager_status not in ("نعم", "لا"):
            flash("يرجى اختيار نعم أو لا لتأكيد الحضور.")
            return redirect(url_for("attendance_manager"))

        course = q(
            "SELECT * FROM courses WHERE id=?",
            (course_id,),
            one=True
        )

        employee = q(
            "SELECT * FROM employees WHERE id=?",
            (employee_id,),
            one=True
        )

        if not course or not employee:
            flash("بيانات الموظف أو الدورة المطلوبة غير موجودة.")
            return redirect(url_for("attendance_manager"))

        registration = q(
            """
            SELECT id FROM course_registrations
            WHERE employee_id=? AND course_id=? AND status='approved'
            """,
            (employee_id, course_id),
            one=True
        )

        if not registration:
            flash("الموظف غير مسجل بالموافقة في هذه الدورة.")
            return redirect(url_for("attendance_manager"))

        if attendance_date not in _course_day_list(course):
            flash("تاريخ الحضور خارج مدة الدورة.")
            return redirect(url_for("attendance_manager"))

        existing = q(
            """
            SELECT id, employee_status
            FROM course_attendance
            WHERE employee_id=? AND course_id=? AND attendance_date=?
            """,
            (employee_id, course_id, attendance_date),
            one=True
        )

        if existing:
            q(
                """
                UPDATE course_attendance
                SET manager_status=?, manager_confirmed_at=?
                WHERE id=?
                """,
                (
                    manager_status,
                    datetime.now().strftime("%Y-%m-%d %H:%M"),
                    existing["id"]
                ),
                commit=True
            )
            attendance_id = existing["id"]
        else:
            q(
                """
                INSERT INTO course_attendance(
                    employee_id,
                    course_id,
                    attendance_date,
                    employee_status,
                    employee_marked_at,
                    manager_status,
                    manager_confirmed_at
                )
                VALUES(?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    employee_id,
                    course_id,
                    attendance_date,
                    "حاضر" if manager_status == "نعم" else "لم يسجل",
                    datetime.now().strftime("%Y-%m-%d %H:%M") if manager_status == "نعم" else None,
                    manager_status,
                    datetime.now().strftime("%Y-%m-%d %H:%M")
                ),
                commit=True
            )
            created = q(
                """
                SELECT id FROM course_attendance
                WHERE employee_id=? AND course_id=? AND attendance_date=?
                """,
                (employee_id, course_id, attendance_date),
                one=True
            )
            attendance_id = created["id"]

        final_status = "حاضر" if manager_status == "نعم" else "غائب"

        existing_attendance = q(
            """
            SELECT id FROM attendance
            WHERE employee_id=? AND course_id=? AND date=?
            """,
            (employee_id, course_id, attendance_date),
            one=True
        )

        if existing_attendance:
            q(
                "UPDATE attendance SET status=? WHERE id=?",
                (final_status, existing_attendance["id"]),
                commit=True
            )
        else:
            q(
                """
                INSERT INTO attendance(employee_id, course_id, status, date)
                VALUES(?, ?, ?, ?)
                """,
                (employee_id, course_id, final_status, attendance_date),
                commit=True
            )

        flash(f"تم تأكيد سجل {employee['name']} في دورة «{course['title']}» بتاريخ {attendance_date}: {final_status}.")
        return redirect(url_for("attendance_manager", course_id=return_course_id, attendance_date=return_date))

    courses = q(
        """
        SELECT * FROM courses
        ORDER BY id DESC
        """
    )

    html = '''
    <div class="card">
        <h2>👨‍💼 تأكيد حافظة حضور الموظفين</h2>
        <p>تصل هنا حافظة حضور الموظفين من بواباتهم. يظهر كل موظف وافق المدير على تسجيله في الدورة لكل يوم من أيام الدورة، ويؤكد مدير التطبيق الحضور بنعم أو لا. إذا لم يسجل الموظف «حاضر» من بوابته، يستطيع مدير التطبيق تثبيت الحالة «لا - غائب» أو «نعم - حاضر» حسب الحضور الفعلي.</p>
    </div>
    '''

    if not courses:
        html += '<div class="empty">لا توجد دورات حتى الآن.</div>'
    else:
        for course in courses:
            employees = q(
                """
                SELECT e.id, e.name, e.department, e.job
                FROM employees e
                JOIN course_registrations cr ON cr.employee_id=e.id
                WHERE cr.course_id=? AND cr.status='approved'
                ORDER BY e.name
                """,
                (course["id"],)
            )

            if not employees:
                continue

            course_days = _course_day_list(course)
            start_date = _parse_course_date(course["start_date"])
            end_date = _parse_course_date(course["end_date"])
            today = date.today()

            # عرض اليوم المطلوب من مدير التطبيق، وإلا اليوم الحالي أو أقرب يوم مناسب.
            selected_day = today.strftime("%Y-%m-%d")
            if selected_course_id == str(course["id"]) and selected_date_query in course_days:
                selected_day = selected_date_query
            elif selected_day not in course_days:
                if start_date and today < start_date:
                    selected_day = course_days[0]
                else:
                    selected_day = course_days[-1]

            day_links = "<div style='margin-bottom:15px;'><strong>أيام الدورة:</strong> "
            for course_day in course_days:
                marker = "background:#123b5d;" if course_day == selected_day else "background:#666;"
                day_links += f'<a class="btn" href="/attendance/manager?course_id={course["id"]}&attendance_date={course_day}" style="{marker}margin:3px;">{course_day}</a>'
            day_links += "</div>"

            html += f'''\n            <div class="card">\n                <h3>📚 {course["title"]}</h3>\n                <p><strong>مدة الدورة:</strong> {course["start_date"] or "غير محدد"} إلى {course["end_date"] or "غير محدد"}</p>\n                {day_links}
                <p><strong>يوم الحضور المعروض:</strong> {selected_day}</p>\n            '''

            html += '''\n            <table>\n                <tr>\n                    <th>الموظف</th>\n                    <th>الإدارة</th>\n                    <th>تسجيل الموظف</th>\n                    <th>تأكيد مدير التطبيق</th>\n                    <th>الإجراء</th>\n                </tr>\n            '''

            for employee in employees:
                record = q(
                    """
                    SELECT * FROM course_attendance
                    WHERE employee_id=? AND course_id=? AND attendance_date=?
                    """,
                    (employee["id"], course["id"], selected_day),
                    one=True
                )

                employee_mark = record["employee_status"] if record else "لم يسجل"
                manager_status = record["manager_status"] if record else None

                if manager_status == "نعم":
                    manager_text = "نعم - حاضر"
                    action = '<span class="alert" style="display:inline-block;background:#e9f7ef;border-right:6px solid #2f6f3e;">تم التأكيد</span>'
                elif manager_status == "لا":
                    manager_text = "لا - غائب"
                    action = '<span class="alert" style="display:inline-block;background:#fff1f0;border-right:6px solid #b42318;">تم التأكيد</span>'
                else:
                    manager_text = "بانتظار التأكيد"
                    action = f'''\n                    <form method="post" style="display:inline-block;margin-left:6px;">\n                        <input type="hidden" name="employee_id" value="{employee["id"]}">\n                        <input type="hidden" name="course_id" value="{course["id"]}">\n                        <input type="hidden" name="attendance_date" value="{selected_day}">\n                        <input type="hidden" name="manager_status" value="نعم">\n                        <button type="submit" style="background:#2f6f3e;">نعم - حاضر</button>\n                    </form>\n                    <form method="post" style="display:inline-block;">\n                        <input type="hidden" name="employee_id" value="{employee["id"]}">\n                        <input type="hidden" name="course_id" value="{course["id"]}">\n                        <input type="hidden" name="attendance_date" value="{selected_day}">\n                        <input type="hidden" name="manager_status" value="لا">\n                        <button type="submit" style="background:#b42318;">لا - غائب</button>\n                    </form>\n                    '''

                html += f'''\n                <tr>\n                    <td>{employee["name"]}</td>\n                    <td>{employee["department"] or ""}</td>\n                    <td>{employee_mark}</td>\n                    <td>{manager_text}</td>\n                    <td>{action}</td>\n                </tr>\n                '''

            html += '</table></div>'

    html += '<a class="btn" href="/attendance/final" style="background:#123b5d;">فتح الحافظة النهائية لمدير النظام</a>'
    return page("تأكيد حضور الموظفين", html)


# ============================================================
# الحافظة النهائية للحضور لدى مدير النظام
# ============================================================

@app.route("/attendance/final", methods=["GET", "POST"])
@admin_required
def attendance_final():

    if request.method == "POST":
        course_id = request.form.get("course_id", "").strip()
        course = q("SELECT * FROM courses WHERE id=?", (course_id,), one=True)

        if not course:
            flash("الدورة المطلوبة غير موجودة.")
            return redirect(url_for("attendance_final"))

        employees = q(
            """
            SELECT e.id
            FROM employees e
            JOIN course_registrations cr ON cr.employee_id=e.id
            WHERE cr.course_id=? AND cr.status='approved'
            """,
            (course_id,)
        )

        days = _course_day_list(course)
        expected_count = len(employees) * len(days)
        confirmed_count = q(
            """
            SELECT COUNT(*) AS total
            FROM course_attendance
            WHERE course_id=? AND manager_status IS NOT NULL
            """,
            (course_id,),
            one=True
        )

        if expected_count == 0:
            flash("لا توجد أسماء موظفين معتمدة في هذه الدورة حتى الآن.")
            return redirect(url_for("attendance_final"))

        if int(confirmed_count["total"] or 0) != expected_count:
            flash("لا يمكن اعتماد حافظة الدورة نهائياً قبل تأكيد حضور أو غياب جميع الموظفين في جميع أيام الدورة.")
            return redirect(url_for("attendance_final"))

        q(
            """
            UPDATE course_attendance
            SET system_finalized_at=COALESCE(system_finalized_at, ?)
            WHERE course_id=? AND manager_status IS NOT NULL
            """,
            (datetime.now().strftime("%Y-%m-%d %H:%M"), course_id),
            commit=True
        )

        flash(f"تم اعتماد حافظة حضور دورة «{course['title']}» نهائياً لدى مدير النظام.")
        return redirect(url_for("attendance_final"))

    courses = q("SELECT * FROM courses ORDER BY id DESC")

    html = '''
    <div class="card">
        <h2>📁 حافظة حضور الدورة النهائية</h2>
        <p>هذه الحافظة النهائية لدى مدير النظام وتوضح الحضور والغياب الفعلي لكل موظف في كل يوم من أيام الدورة بعد تأكيد مدير التطبيق.</p>
    </div>
    '''

    if not courses:
        html += '<div class="empty">لا توجد دورات حتى الآن.</div>'
    else:
        for course in courses:
            employees = q(
                """
                SELECT e.id, e.name, e.department, e.job
                FROM employees e
                JOIN course_registrations cr ON cr.employee_id=e.id
                WHERE cr.course_id=? AND cr.status='approved'
                ORDER BY e.name
                """,
                (course["id"],)
            )

            days = _course_day_list(course)
            expected_count = len(employees) * len(days)
            confirmed_count = q(
                "SELECT COUNT(*) AS total FROM course_attendance ca JOIN course_registrations cr ON cr.employee_id=ca.employee_id AND cr.course_id=ca.course_id AND cr.status='approved' WHERE ca.course_id=? AND ca.manager_status IS NOT NULL",
                (course["id"],),
                one=True
            )
            confirmed = int(confirmed_count["total"] or 0)
            finalized_count = q(
                "SELECT COUNT(*) AS total FROM course_attendance ca JOIN course_registrations cr ON cr.employee_id=ca.employee_id AND cr.course_id=ca.course_id AND cr.status='approved' WHERE ca.course_id=? AND ca.system_finalized_at IS NOT NULL",
                (course["id"],),
                one=True
            )
            finalized = int(finalized_count["total"] or 0)

            present_count = q(
                "SELECT COUNT(*) AS total FROM course_attendance WHERE course_id=? AND manager_status='نعم'",
                (course["id"],),
                one=True
            )
            absent_count = q(
                "SELECT COUNT(*) AS total FROM course_attendance WHERE course_id=? AND manager_status='لا'",
                (course["id"],),
                one=True
            )

            html += f'''\n            <div class="card">\n                <h3>📚 {course["title"]}</h3>\n                <p><strong>تاريخ البداية:</strong> {course["start_date"] or "غير محدد"}<br>\n                <strong>تاريخ النهاية:</strong> {course["end_date"] or "غير محدد"}</p>\n                <p><strong>إجمالي السجلات المطلوبة:</strong> {expected_count}\n                &nbsp; | &nbsp; <strong>حاضر فعلي:</strong> {present_count["total"] or 0}\n                &nbsp; | &nbsp; <strong>غائب فعلي:</strong> {absent_count["total"] or 0}\n                &nbsp; | &nbsp; <strong>المؤكد:</strong> {confirmed} / {expected_count}</p>\n            '''

            if employees:
                html += '''\n                <table>\n                    <tr>\n                        <th>اسم الموظف</th>\n                        <th>الإدارة</th>\n                        <th>اسم الدورة</th><th>تاريخ الحضور</th>\n                        <th>تسجيل الموظف</th>\n                        <th>تأكيد مدير التطبيق</th>\n                        <th>الحالة الفعلية</th>\n                        <th>حالة الاعتماد النهائي</th><th>إجمالي الحضور والغياب</th>\n                    </tr>\n                '''

                for day in days:
                    for employee in employees:
                        record = q(
                            """
                            SELECT * FROM course_attendance
                            WHERE employee_id=? AND course_id=? AND attendance_date=?
                            """,
                            (employee["id"], course["id"], day),
                            one=True
                        )

                        employee_status = record["employee_status"] if record else "لم يسجل"
                        manager_status = record["manager_status"] if record else None
                        manager_text = manager_status or "بانتظار التأكيد"
                        actual = "حاضر" if manager_status == "نعم" else ("غائب" if manager_status == "لا" else "غير محدد")
                        final = "معتمد نهائياً" if record and record["system_finalized_at"] else "غير معتمد"

                        html += f'''\n                        <tr>\n                            <td>{employee["name"]}</td>\n                            <td>{employee["department"] or ""}</td>\n                            <td>{day}</td>\n                            <td>{employee_status}</td>\n                            <td>{manager_text}</td>\n                            <td>{actual}</td>\n                            <td>{final}</td>\n                        </tr>\n                        '''

                html += '</table>'
            else:
                html += '<div class="empty">لا توجد أسماء موظفين تمت الموافقة على تسجيلهم في هذه الدورة.</div>'

            if expected_count > 0 and confirmed == expected_count and finalized < expected_count:
                html += f'''\n                <form method="post">\n                    <input type="hidden" name="course_id" value="{course["id"]}">\n                    <button type="submit" style="background:#123b5d;">اعتماد الحافظة نهائياً لدى مدير النظام</button>\n                </form>\n                '''
            elif expected_count > 0 and finalized == expected_count:
                html += '<div class="alert" style="background:#e9f7ef;border-right:6px solid #2f6f3e;">✅ حافظة هذه الدورة معتمدة نهائياً لدى مدير النظام.</div>'
            elif expected_count > 0:
                html += '<div class="alert">⏳ الحافظة غير مكتملة بعد. يجب على مدير التطبيق تأكيد حضور أو غياب جميع الموظفين في جميع أيام الدورة.</div>'

            html += '</div>'

    return page("الحافظة النهائية للحضور", html)


# ============================================================
# تقييم الموظفين
# ============================================================
# ============================================================
# ============================================================

@app.route(
    "/evaluations",
    methods=["GET", "POST"]
)
@admin_required
def evaluations():

    if request.method == "POST":

        employee_id = request.form.get("employee_id", "").strip()
        course_id = request.form.get("course_id", "").strip()
        attendance_status = request.form.get("attendance_status", "").strip()
        strengths = request.form.get("strengths", "").strip()
        notes = request.form.get("notes", "").strip()

        score_fields = [
            "participation",
            "comprehension",
            "application",
            "benefit",
            "discipline",
        ]

        scores = {}

        if not employee_id or not course_id:
            flash("يرجى اختيار الموظف واسم الدورة.")
            return redirect(url_for("evaluations"))

        try:
            for field in score_fields:
                value = int(request.form.get(field, "0").strip())
                if value < 1 or value > 5:
                    raise ValueError
                scores[field] = value
        except ValueError:
            flash("يرجى اختيار تقييم صحيح من 1 إلى 5 لجميع عناصر التقييم.")
            return redirect(url_for("evaluations"))

        # التقييم النهائي من 100 محسوب تلقائياً من متوسط عناصر التقييم الخمسة.
        final_score = round(
            sum(scores.values()) / len(scores) * 20
        )

        if final_score >= 90:
            grade = "ممتاز"
        elif final_score >= 80:
            grade = "جيد جداً"
        elif final_score >= 70:
            grade = "جيد"
        elif final_score >= 60:
            grade = "مقبول"
        else:
            grade = "ضعيف"

        q(
            """
            INSERT INTO evaluations(
                employee_id,
                course_id,
                rating,
                attendance_status,
                participation,
                comprehension,
                application,
                benefit,
                discipline,
                final_score,
                grade,
                strengths,
                notes,
                created_at
            )
            VALUES(
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                employee_id,
                course_id,
                round(final_score / 20),
                attendance_status,
                scores["participation"],
                scores["comprehension"],
                scores["application"],
                scores["benefit"],
                scores["discipline"],
                final_score,
                grade,
                strengths,
                notes,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
            commit=True
        )

        flash("تم حفظ تقييم الموظف بنجاح.")
        return redirect(url_for("evaluations"))

    employees_rows = q(
        """
        SELECT id, name, department, job
        FROM employees
        WHERE username<>?
        ORDER BY name
        """,
        (ADMIN_EMAIL,)
    )

    courses_rows = q(
        """
        SELECT id, title
        FROM courses
        ORDER BY id DESC
        """
    )

    evaluation_rows = q(
        """
        SELECT
            v.id,
            v.attendance_status,
            v.participation,
            v.comprehension,
            v.application,
            v.benefit,
            v.discipline,
            v.final_score,
            v.grade,
            v.rating,
            v.strengths,
            v.notes,
            v.created_at,
            e.name AS employee_name,
            e.department,
            e.job,
            c.title AS course_title
        FROM evaluations v
        JOIN employees e ON e.id=v.employee_id
        JOIN courses c ON c.id=v.course_id
        ORDER BY v.id DESC
        """
    )

    employee_options = '<option value="">اختر الموظف</option>'
    for row in employees_rows:
        employee_options += f'<option value="{row["id"]}" data-department="{row["department"] or ""}" data-job="{row["job"] or ""}">{row["name"]}</option>'

    course_options = '<option value="">اختر اسم الدورة</option>'
    for row in courses_rows:
        course_options += f'<option value="{row["id"]}">{row["title"]}</option>'

    form = f"""
    <div class="card">
        <h2>⭐ تقييم الموظفين بعد إتمام الدورات</h2>
        <p>تقييم كل موظف بعد إتمام الدورة التدريبية ومتابعة مستوى الأداء والاستفادة والتطبيق.</p>
    </div>

    <div class="form">
        <form method="post">

            <label>اسم الموظف</label>
            <select name="employee_id" required>
                {employee_options}
            </select>

            <label>المسمى الوظيفي / الإدارة</label>
            <div id="employee_info" class="card" style="margin:0 0 12px;">اختر الموظف لعرض المسمى الوظيفي والإدارة.</div>

            <label>اسم الدورة</label>
            <select name="course_id" required>
                {course_options}
            </select>

            <label>الحضور</label>
            <select name="attendance_status">
                <option value="">اختر حالة الحضور</option>
                <option value="حاضر">حاضر</option>
                <option value="حاضر جزئياً">حاضر جزئياً</option>
                <option value="غائب">غائب</option>
            </select>

            <h3>عناصر التقييم</h3>

            <label>المشاركة والتفاعل</label>
            <select name="participation" required>
                <option value="">اختر التقييم</option>
                <option value="1">1 - ضعيف</option>
                <option value="2">2 - مقبول</option>
                <option value="3">3 - جيد</option>
                <option value="4">4 - جيد جداً</option>
                <option value="5">5 - ممتاز</option>
            </select>

            <label>استيعاب محتوى الدورة</label>
            <select name="comprehension" required>
                <option value="">اختر التقييم</option>
                <option value="1">1 - ضعيف</option>
                <option value="2">2 - مقبول</option>
                <option value="3">3 - جيد</option>
                <option value="4">4 - جيد جداً</option>
                <option value="5">5 - ممتاز</option>
            </select>

            <label>القدرة على تطبيق ما تم تعلمه</label>
            <select name="application" required>
                <option value="">اختر التقييم</option>
                <option value="1">1 - ضعيف</option>
                <option value="2">2 - مقبول</option>
                <option value="3">3 - جيد</option>
                <option value="4">4 - جيد جداً</option>
                <option value="5">5 - ممتاز</option>
            </select>

            <label>مدى الاستفادة من الدورة</label>
            <select name="benefit" required>
                <option value="">اختر التقييم</option>
                <option value="1">1 - ضعيف</option>
                <option value="2">2 - مقبول</option>
                <option value="3">3 - جيد</option>
                <option value="4">4 - جيد جداً</option>
                <option value="5">5 - ممتاز</option>
            </select>

            <label>الالتزام والانضباط</label>
            <select name="discipline" required>
                <option value="">اختر التقييم</option>
                <option value="1">1 - ضعيف</option>
                <option value="2">2 - مقبول</option>
                <option value="3">3 - جيد</option>
                <option value="4">4 - جيد جداً</option>
                <option value="5">5 - ممتاز</option>
            </select>

            <label>نقاط القوة / مستوى الاستفادة</label>
            <textarea name="strengths" rows="4" placeholder="اكتب نقاط القوة ومستوى استفادة الموظف من الدورة"></textarea>

            <label>ملاحظات وتوصيات</label>
            <textarea name="notes" rows="4" placeholder="اكتب الملاحظات والتوصيات"></textarea>

            <div class="card">
                <strong>التقييم النهائي من 100 والتقدير يتم حسابهما تلقائياً بعد الحفظ.</strong>
            </div>

            <button type="submit">💾 حفظ تقييم الموظف</button>
        </form>

        <p class="card" style="margin-top:12px;">سيتم حفظ الإدارة والمسمى الوظيفي مع التقييم وعرضهما في سجل التقييمات.</p>
    </div>

    <h2>📋 التقييمات المسجلة</h2>
    """

    table = """
    <div style="overflow-x:auto;">
    <table>
        <tr>
            <th>م</th>
            <th>اسم الموظف</th>
            <th>الإدارة</th>
            <th>المسمى الوظيفي</th>
            <th>اسم الدورة</th>
            <th>الحضور</th>
            <th>المشاركة</th>
            <th>الاستيعاب</th>
            <th>التطبيق</th>
            <th>الاستفادة</th>
            <th>الانضباط</th>
            <th>النتيجة /100</th>
            <th>التقدير</th>
            <th>نقاط القوة / الاستفادة</th>
            <th>الملاحظات والتوصيات</th>
            <th>التاريخ</th>
            <th>إجراء</th>
        </tr>
    """

    if evaluation_rows:
        for index, row in enumerate(evaluation_rows, start=1):
            table += f"""
            <tr>
                <td>{index}</td>
                <td>{row["employee_name"]}</td>
                <td>{row["department"] or ""}</td>
                <td>{row["job"] or ""}</td>
                <td>{row["course_title"]}</td>
                <td>{row["attendance_status"] or ""}</td>
                <td>{row["participation"] or ""}/5</td>
                <td>{row["comprehension"] or ""}/5</td>
                <td>{row["application"] or ""}/5</td>
                <td>{row["benefit"] or ""}/5</td>
                <td>{row["discipline"] or ""}/5</td>
                <td>{row["final_score"] if row["final_score"] is not None else ""}</td>
                <td>{row["grade"] or ""}</td>
                <td>{row["strengths"] or ""}</td>
                <td>{row["notes"] or ""}</td>
                <td>{row["created_at"]}</td>
                <td><a href="/evaluations/edit/{row["id"]}">تعديل</a></td>
            </tr>
            """
    else:
        table += '<tr><td colspan="17">لا توجد تقييمات مسجلة حتى الآن.</td></tr>'

    table += "</table></div>"

    summary_rows = q(
        """
        SELECT
            c.title AS course_title,
            COUNT(v.id) AS evaluation_count,
            ROUND(AVG(v.final_score)::numeric, 1) AS average_score,
            MAX(v.final_score) AS highest_score,
            MIN(v.final_score) AS lowest_score
        FROM evaluations v
        JOIN courses c ON c.id=v.course_id
        GROUP BY c.id, c.title
        ORDER BY c.id DESC
        """
    )

    summary = """
    <h2>📊 ملخص تقييم الدورات</h2>
    <div style="overflow-x:auto;">
    <table>
        <tr>
            <th>اسم الدورة</th>
            <th>عدد التقييمات</th>
            <th>متوسط التقييم</th>
            <th>أعلى تقييم</th>
            <th>أقل تقييم</th>
        </tr>
    """
    if summary_rows:
        for row in summary_rows:
            summary += f"""
            <tr>
                <td>{row["course_title"]}</td>
                <td>{row["evaluation_count"]}</td>
                <td>{row["average_score"]}/100</td>
                <td>{row["highest_score"]}/100</td>
                <td>{row["lowest_score"]}/100</td>
            </tr>
            """
    else:
        summary += '<tr><td colspan="5">لا توجد بيانات تقييم حتى الآن.</td></tr>'
    summary += "</table></div>"

    return page("تقييم الموظفين", form + table + summary)


@app.route("/evaluations/edit/<int:evaluation_id>", methods=["GET", "POST"])
@admin_required
def edit_evaluation(evaluation_id):

    existing = q(
        """
        SELECT * FROM evaluations WHERE id=?
        """,
        (evaluation_id,),
        one=True
    )

    if not existing:
        flash("التقييم المطلوب غير موجود.")
        return redirect(url_for("evaluations"))

    employees_rows = q(
        """SELECT id, name, department, job FROM employees WHERE username<>? ORDER BY name""",
        (ADMIN_EMAIL,)
    )
    courses_rows = q("""SELECT id, title FROM courses ORDER BY id DESC""")

    if request.method == "POST":
        attendance_status = request.form.get("attendance_status", "").strip()
        strengths = request.form.get("strengths", "").strip()
        notes = request.form.get("notes", "").strip()
        values = {}
        try:
            for field in ["participation", "comprehension", "application", "benefit", "discipline"]:
                value = int(request.form.get(field, "0").strip())
                if value < 1 or value > 5:
                    raise ValueError
                values[field] = value
        except ValueError:
            flash("يرجى اختيار تقييم صحيح من 1 إلى 5 لجميع عناصر التقييم.")
            return redirect(url_for("edit_evaluation", evaluation_id=evaluation_id))

        final_score = round(sum(values.values()) / 5 * 20)
        if final_score >= 90:
            grade = "ممتاز"
        elif final_score >= 80:
            grade = "جيد جداً"
        elif final_score >= 70:
            grade = "جيد"
        elif final_score >= 60:
            grade = "مقبول"
        else:
            grade = "ضعيف"

        q(
            """
            UPDATE evaluations SET
                attendance_status=?, participation=?, comprehension=?, application=?,
                benefit=?, discipline=?, final_score=?, grade=?, rating=?, strengths=?, notes=?
            WHERE id=?
            """,
            (attendance_status, values["participation"], values["comprehension"], values["application"],
             values["benefit"], values["discipline"], final_score, grade, round(final_score/20), strengths, notes, evaluation_id),
            commit=True
        )
        flash("تم تعديل تقييم الموظف بنجاح.")
        return redirect(url_for("evaluations"))

    employee_options = ""
    for row in employees_rows:
        selected = " selected" if row["id"] == existing["employee_id"] else ""
        employee_options += f'<option value="{row["id"]}"{selected}>{row["name"]}</option>'

    course_options = ""
    for row in courses_rows:
        selected = " selected" if row["id"] == existing["course_id"] else ""
        course_options += f'<option value="{row["id"]}"{selected}>{row["title"]}</option>'

    def opts(current):
        labels = {1:"ضعيف",2:"مقبول",3:"جيد",4:"جيد جداً",5:"ممتاز"}
        html = '<option value="">اختر التقييم</option>'
        for n, label in labels.items():
            selected = " selected" if current == n else ""
            html += f'<option value="{n}"{selected}>{n} - {label}</option>'
        return html

    body=f"""
    <div class="card"><h2>✏️ تعديل تقييم الموظف</h2><p>تعديل التقييم المحفوظ مع الاحتفاظ بباقي بيانات النظام.</p></div>
    <div class="form"><form method="post">
        <label>اسم الموظف</label><select disabled>{employee_options}</select>
        <label>اسم الدورة</label><select disabled>{course_options}</select>
        <label>الحضور</label><select name="attendance_status">
            <option value="">اختر حالة الحضور</option>
            <option value="حاضر" {"selected" if existing["attendance_status"]=="حاضر" else ""}>حاضر</option>
            <option value="حاضر جزئياً" {"selected" if existing["attendance_status"]=="حاضر جزئياً" else ""}>حاضر جزئياً</option>
            <option value="غائب" {"selected" if existing["attendance_status"]=="غائب" else ""}>غائب</option>
        </select>
        <label>المشاركة والتفاعل</label><select name="participation" required>{opts(existing["participation"])}</select>
        <label>استيعاب محتوى الدورة</label><select name="comprehension" required>{opts(existing["comprehension"])}</select>
        <label>القدرة على تطبيق ما تم تعلمه</label><select name="application" required>{opts(existing["application"])}</select>
        <label>مدى الاستفادة من الدورة</label><select name="benefit" required>{opts(existing["benefit"])}</select>
        <label>الالتزام والانضباط</label><select name="discipline" required>{opts(existing["discipline"])}</select>
        <label>نقاط القوة / مستوى الاستفادة</label><textarea name="strengths" rows="4">{existing["strengths"] or ""}</textarea>
        <label>ملاحظات وتوصيات</label><textarea name="notes" rows="4">{existing["notes"] or ""}</textarea>
        <button type="submit">💾 حفظ التعديل</button>
        <a href="/evaluations" style="display:block;text-align:center;margin-top:12px;">العودة إلى التقييمات</a>
    </form></div>
    """
    return page("تعديل تقييم الموظف", body)


# ============================================================
# التعاميم
# ============================================================

@app.route(
    "/messages",
    methods=["GET", "POST"]
)
@admin_required
def messages():

    if request.method == "POST":

        title = request.form.get(
            "title",
            ""
        ).strip()

        body = request.form.get(
            "body",
            ""
        ).strip()

        if not title or not body:

            flash(
                "يرجى إدخال عنوان ونص التعميم"
            )

        else:

            created_at = datetime.now().strftime(
                "%Y-%m-%d %H:%M"
            )

            q(
                """
                INSERT INTO messages(
                    title,
                    body,
                    created_at
                )
                VALUES(
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    title,
                    body,
                    created_at
                ),
                commit=True
            )

            q(
                """
                INSERT INTO notifications(
                    title,
                    body,
                    created_at
                )
                VALUES(
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    "📢 تعميم جديد",
                    body,
                    created_at
                ),
                commit=True
            )

            new_message = q(
                """
                SELECT id
                FROM messages
                WHERE title=? AND created_at=?
                ORDER BY id DESC
                LIMIT 1
                """,
                (
                    title,
                    created_at
                ),
                one=True
            )

            if new_message:
                _send_push_to_all(
                    "📢 تعميم جديد",
                    body,
                    "/employee",
                    f"message:{new_message['id']}"
                )

            flash(
                "تم نشر التعميم وإرسال إشعار للموظفين"
            )

    rows = q(
        """
        SELECT *
        FROM messages
        ORDER BY id DESC
        """
    )

    form = """
    <div class="form">

        <form method="post">

            <input
                name="title"
                placeholder="عنوان التعميم"
                required
            >

            <textarea
                name="body"
                rows="5"
                placeholder="نص التعميم"
                required
            ></textarea>

            <button type="submit">
                نشر
            </button>

        </form>

    </div>
    """

    items = ""

    if rows:

        for row in rows:

            items += f"""
            <div class="card">

                <h3>
                    {row["title"]}
                </h3>

                <p>
                    {row["body"]}
                </p>

                <small>
                    {row["created_at"]}
                </small>

            </div>
            """

    else:

        items = """
        <div class="empty">
            لا توجد تعاميم منشورة حالياً.
        </div>
        """

    return page(
        "التعاميم والتواصل",
        form + items
    )


# ============================================================
# مراسلة مدير النظام
# ============================================================


@app.route("/api/employee/heartbeat", methods=["POST"])
@emp_required
def employee_heartbeat():

    employee_id=session.get("employee_id")
    q(
        """
        UPDATE employees
        SET last_seen=?
        WHERE id=?
        """,
        (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            employee_id
        ),
        commit=True
    )

    return jsonify({"ok":True})


def _employee_is_online(last_seen):

    if not last_seen:
        return False

    try:
        seen=datetime.strptime(
            str(last_seen),
            "%Y-%m-%d %H:%M:%S"
        )
        return (datetime.now()-seen).total_seconds()<=60
    except Exception:
        return False


@app.route("/api/admin/employee-status")
@admin_required
def admin_employee_status():

    rows=q(
        """
        SELECT id,name,department,job,last_seen
        FROM employees
        WHERE username<>? AND username<>?
        ORDER BY name
        """,
        ("admin",ADMIN_EMAIL)
    )

    return jsonify({
        "ok":True,
        "employees":[
            {
                "id":row["id"],
                "name":row["name"],
                "department":row["department"] or "",
                "job":row["job"] or "",
                "online":_employee_is_online(row["last_seen"])
            }
            for row in rows
        ]
    })


@app.route("/api/admin/unread-direct-count", methods=["GET"])
@admin_required
def admin_unread_direct_count():
    row = q(
        """
        SELECT COUNT(*) AS count
        FROM direct_messages
        WHERE sender_role='employee'
          AND read_at IS NULL
        """,
        one=True
    )
    latest = q(
        """
        SELECT d.employee_id, e.name AS sender_name
        FROM direct_messages d
        JOIN employees e
            ON e.id=d.employee_id
        WHERE d.sender_role='employee'
          AND d.read_at IS NULL
        ORDER BY d.id DESC
        LIMIT 1
        """,
        one=True
    )

    return jsonify({
        "ok": True,
        "count": int(row["count"] or 0),
        "latest_sender_name": (
            latest["sender_name"]
            if latest else ""
        ),
        "latest_employee_id": (
            int(latest["employee_id"])
            if latest and latest["employee_id"] is not None else None
        )
    })


@app.route("/api/admin/direct-chat/<int:employee_id>", methods=["GET","POST"])
@admin_required
def admin_direct_chat(employee_id):

    employee=q(
        """
        SELECT id,name,department,job,last_seen
        FROM employees
        WHERE id=?
        """,
        (employee_id,),
        one=True
    )

    if not employee:
        return jsonify({"ok":False,"message":"الموظف غير موجود."}),404

    if request.method=="POST":

        data=request.get_json(silent=True) or {}
        body=str(data.get("body","")).strip()

        if not body:
            return jsonify({"ok":False,"message":"اكتب الرسالة أولاً."}),400

        now=datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        q(
            """
            INSERT INTO direct_messages(
                employee_id,sender_role,body,created_at
            )
            VALUES(?, 'admin', ?, ?)
            """,
            (employee_id,body,now),
            commit=True
        )

        _send_push_to_employee(
            employee_id,
            "💬 رسالة جديدة من مدير النظام",
            body[:150],
            "/employee/messages",
            "direct-chat:"+str(employee_id)+":"+now
        )

    rows=q(
        """
        SELECT id,sender_role,body,created_at
        FROM direct_messages
        WHERE employee_id=?
        ORDER BY id ASC
        """,
        (employee_id,)
    )

    q(
        """
        UPDATE direct_messages
        SET read_at=?
        WHERE employee_id=?
          AND sender_role='employee'
          AND read_at IS NULL
        """,
        (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            employee_id
        ),
        commit=True
    )

    return jsonify({
        "ok":True,
        "employee":{
            "id":employee["id"],
            "name":employee["name"],
            "department":employee["department"] or "",
            "job":employee["job"] or "",
            "online":_employee_is_online(employee["last_seen"])
        },
        "messages":[
            {
                "id":row["id"],
                "sender_role":row["sender_role"],
                "body":row["body"],
                "created_at":row["created_at"]
            }
            for row in rows
        ]
    })


@app.route("/api/employee/unread-direct-count", methods=["GET"])
@emp_required
def employee_unread_direct_count():
    employee_id = session.get("employee_id")

    row = q(
        """
        SELECT COUNT(*) AS count
        FROM direct_messages
        WHERE employee_id=?
          AND sender_role='admin'
          AND read_at IS NULL
        """,
        (employee_id,),
        one=True
    )

    return jsonify({
        "ok": True,
        "count": int(row["count"] or 0)
    })


@app.route("/api/employee/direct-chat", methods=["GET","POST"])
@emp_required
def employee_direct_chat():

    employee_id=session.get("employee_id")

    if request.method=="POST":

        data=request.get_json(silent=True) or {}
        body=str(data.get("body","")).strip()

        if not body:
            return jsonify({"ok":False,"message":"اكتب الرسالة أولاً."}),400

        now=datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        q(
            """
            INSERT INTO direct_messages(
                employee_id,sender_role,body,created_at
            )
            VALUES(?, 'employee', ?, ?)
            """,
            (employee_id,body,now),
            commit=True
        )

        try:
            employee = q(
                """
                SELECT name
                FROM employees
                WHERE id=?
                """,
                (employee_id,),
                one=True
            )

            admin = q(
                """
                SELECT id
                FROM employees
                WHERE username=?
                """,
                (ADMIN_EMAIL,),
                one=True
            )

            if admin:
                sender_name = (
                    employee["name"]
                    if employee
                    else "موظف"
                )

                _send_push_to_employee(
                    admin["id"],
                    f"📩 رسالة واردة من: {sender_name}",
                    f"رسالة جديدة من الموظف: {sender_name}\\n{body[:150]}",
                    "/admin/employee-chat/" + str(employee_id),
                    "employee-message:" + str(employee_id) + ":" + now
                )
        except Exception:
            pass

    rows=q(
        """
        SELECT id,sender_role,body,created_at
        FROM direct_messages
        WHERE employee_id=?
        ORDER BY id ASC
        """,
        (employee_id,)
    )

    q(
        """
        UPDATE direct_messages
        SET read_at=?
        WHERE employee_id=?
          AND sender_role='admin'
          AND read_at IS NULL
        """,
        (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            employee_id
        ),
        commit=True
    )

    return jsonify({
        "ok":True,
        "messages":[
            {
                "id":row["id"],
                "sender_role":row["sender_role"],
                "body":row["body"],
                "created_at":row["created_at"]
            }
            for row in rows
        ]
    })


@app.route("/employee/messages", methods=["GET"])
@emp_required
def employee_messages():

    body="""
    <div class="card" style="border-right:6px solid #123b5d;">
        <h3>💬 مراسلة مدير النظام</h3>
        <p>محادثة مباشرة مع مدير النظام. يمكنك الرد وإرسال الرسائل من هنا.</p>
    </div>

    <div class="card">
        <div id="employeeChat" style="min-height:280px;max-height:55vh;overflow-y:auto;background:#f6f8fa;border:1px solid #d8dee4;border-radius:12px;padding:12px;"></div>
        <form id="employeeChatForm" style="margin-top:10px;">
            <textarea id="employeeChatInput" rows="3" placeholder="اكتب رسالتك إلى مدير النظام..." required></textarea>
            <button type="submit" style="background:#123b5d;">📨 إرسال</button>
        </form>
    </div>

    <script>
    (function(){
        const box=document.getElementById("employeeChat");
        const form=document.getElementById("employeeChatForm");
        const input=document.getElementById("employeeChatInput");
        if(!box||!form||!input){return;}

        let lastCount=-1;

        function esc(v){
            return String(v||"")
                .replace(/&/g,"&amp;")
                .replace(/</g,"&lt;")
                .replace(/>/g,"&gt;")
                .replace(/"/g,"&quot;")
                .replace(/'/g,"&#039;");
        }

        async function loadChat(){
            try{
                const response=await fetch(
                    "/api/employee/direct-chat",
                    {cache:"no-store"}
                );
                const data=await response.json();
                if(!data.ok){return;}

                const messages=data.messages||[];

                if(messages.length!==lastCount){
                    box.innerHTML=messages.length
                        ?messages.map(function(m){
                            const mine=m.sender_role==="employee";
                            return '<div style="display:flex;justify-content:'+
                                (mine?"flex-start":"flex-end")+
                                ';margin:8px 0;"><div style="max-width:82%;padding:10px 13px;border-radius:14px;background:'+
                                (mine?"#e9eef3":"#123b5d")+
                                ';color:'+(mine?"#222":"#fff")+
                                ';"><div>'+esc(m.body)+
                                '</div><small style="opacity:.75;">'+
                                esc(m.created_at)+
                                '</small></div></div>';
                        }).join("")
                        :'<div class="empty">لا توجد رسائل حتى الآن.</div>';

                    box.scrollTop=box.scrollHeight;
                    lastCount=messages.length;
                }
            }catch(e){}
        }

        form.addEventListener("submit",async function(event){
            event.preventDefault();
            const body=input.value.trim();
            if(!body){return;}

            input.disabled=true;

            try{
                const response=await fetch(
                    "/api/employee/direct-chat",
                    {
                        method:"POST",
                        headers:{"Content-Type":"application/json"},
                        body:JSON.stringify({body:body})
                    }
                );

                const data=await response.json();

                if(data.ok){
                    input.value="";
                    lastCount=-1;
                    await loadChat();
                }else{
                    alert(data.message||"تعذر إرسال الرسالة.");
                }
            }catch(e){
                alert("تعذر الاتصال بالخادم.");
            }finally{
                input.disabled=false;
                input.focus();
            }
        });

        loadChat();
        setInterval(loadChat,3000);
    })();
    </script>
    """

    return page("مراسلة مدير النظام",body)



@app.route("/admin/employee-chat/<int:employee_id>", methods=["GET","POST"])
@admin_required
def admin_employee_chat_page(employee_id):

    employee=q(
        """
        SELECT id,name,department,job,last_seen
        FROM employees
        WHERE id=?
        """,
        (employee_id,),
        one=True
    )

    if not employee:
        return redirect("/employee-messages")

    if request.method=="POST":
        body=request.form.get("body","").strip()

        if body:
            now=datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            q(
                """
                INSERT INTO direct_messages(
                    employee_id,sender_role,body,created_at
                )
                VALUES(?, 'admin', ?, ?)
                """,
                (employee_id,body,now),
                commit=True
            )

            try:
                unread_row = q(
                    """
                    SELECT COUNT(*) AS count
                    FROM direct_messages
                    WHERE employee_id=?
                      AND sender_role='admin'
                      AND read_at IS NULL
                    """,
                    (employee_id,),
                    one=True
                )

                unread_count = int(unread_row["count"] or 0)

                unread_text = (
                    "يوجد لديك رسالة من مدير النظام."
                    if unread_count == 1
                    else f"يوجد لديك {unread_count} رسائل غير مقروءة من مدير النظام."
                )

                _send_push_to_employee(
                    employee_id,
                    "📩 يوجد لديك رسالة من مدير النظام",
                    unread_text,
                    "/employee/messages",
                    "direct-chat:"+str(employee_id)+":"+now
                )
            except Exception:
                pass

        return redirect("/admin/employee-chat/"+str(employee_id))

    rows=q(
        """
        SELECT id,sender_role,body,created_at
        FROM direct_messages
        WHERE employee_id=?
        ORDER BY id ASC
        """,
        (employee_id,)
    )

    q(
        """
        UPDATE direct_messages
        SET read_at=?
        WHERE employee_id=?
          AND sender_role='employee'
          AND read_at IS NULL
        """,
        (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            employee_id
        ),
        commit=True
    )

    messages_html="".join(
        (
            '<div style="display:flex;justify-content:'+
            ("flex-start" if row["sender_role"]=="admin" else "flex-end")+
            ';margin:8px 0;">'+
            '<div style="max-width:85%;padding:11px 14px;border-radius:14px;background:'+
            ("#123b5d" if row["sender_role"]=="admin" else "#e9eef3")+
            ';color:'+
            ("#fff" if row["sender_role"]=="admin" else "#222")+
            ';">'+
            '<div>'+escape(str(row["body"] or ""))+'</div>'+
            '<small style="opacity:.75;">'+escape(str(row["created_at"] or ""))+
            '</small></div></div>'
        )
        for row in rows
    )

    if not messages_html:
        messages_html='<div style="text-align:center;color:#777;padding:50px 10px;">لا توجد رسائل بعد. ابدأ المحادثة.</div>'

    online=_employee_is_online(employee["last_seen"])
    name=escape(str(employee["name"] or ""))
    department=escape(str(employee["department"] or ""))
    job=escape(str(employee["job"] or ""))

    body=f"""
    <div class="card" style="border-right:6px solid #123b5d;">
        <a href="/employee-messages">↩ العودة إلى رسائل الموظفين</a>
        <h2 style="color:#123b5d;margin:14px 0 6px;">💬 {name}</h2>
        <div style="color:#666;">{department}{' - '+job if job else ''}</div>
        <div style="margin-top:6px;color:{'#16833c' if online else '#777'};">
            {'🟢 متصل الآن' if online else '⚪ غير متصل'}
        </div>
    </div>

    <div class="card">
        <div style="min-height:300px;max-height:55vh;overflow-y:auto;background:#f6f8fa;border:1px solid #d8dee4;border-radius:12px;padding:12px;">
            {messages_html}
        </div>

        <form method="POST" action="/admin/employee-chat/{employee_id}" style="margin-top:12px;">
            <textarea name="body" rows="3"
                      placeholder="اكتب رسالتك إلى {name}..."
                      required></textarea>
            <button type="submit" style="background:#123b5d;">📨 إرسال الرسالة</button>
        </form>
    </div>
    """

    return page("محادثة الموظف",body)


@app.route("/employee-messages", methods=["GET"])
@admin_required
def employee_messages_admin():

    body="""
    <div class="card" style="border-right:6px solid #123b5d;">
        <h3>💬 رسائل الموظفين</h3>
        <p>
            جميع الموظفين يظهرون هنا.
            <span style="color:#19a34a;font-weight:bold;">●</span>
            الأخضر يعني أن الموظف متصل بالتطبيق.
            يتم تحديث الحالة تلقائياً.
        </p>
    </div>

    <div id="adminMessenger" style="display:grid;grid-template-columns:minmax(240px,34%) 1fr;gap:12px;">
        <div class="card" style="margin:0;padding:8px;max-height:68vh;overflow-y:auto;">
            <div id="adminEmployeeList">
                <div class="empty">جارٍ تحميل الموظفين...</div>
            </div>
        </div>

        <div class="card" style="margin:0;padding:10px;">
            <div id="adminChatHeader" style="font-weight:bold;font-size:20px;padding:8px;border-bottom:1px solid #ddd;">
                اختر موظفاً من القائمة
            </div>

            <div id="adminChatMessages" style="height:46vh;overflow-y:auto;background:#f6f8fa;border:1px solid #d8dee4;border-radius:12px;padding:12px;margin-top:10px;">
                <div class="empty">اضغط على اسم الموظف لفتح المحادثة.</div>
            </div>

            <form id="adminChatForm" style="display:none;margin-top:10px;">
                <textarea id="adminChatInput" rows="3" placeholder="اكتب رسالتك للموظف..." required></textarea>
                <button type="submit" style="background:#123b5d;">📨 إرسال</button>
            </form>
        </div>
    </div>

    <style>
    .admin-employee-item{
        width:100%;
        display:block;
        text-align:right;
        border:1px solid #e1e5e9;
        background:#fff !important;
        color:#123b5d !important;
        border-bottom:1px solid #e1e5e9;
        padding:14px 10px;
        cursor:pointer;
        border-radius:10px;
        margin-bottom:6px;
        position:relative;
        z-index:5;
        pointer-events:auto;
    }
    .admin-employee-item strong,
    .admin-employee-item div{
        color:#123b5d !important;
    }
    .admin-employee-item:hover,
    .admin-employee-item.selected{
        background:#eef4f8 !important;
    }
    .admin-employee-item.selected,
    .admin-employee-item:hover{
        background:#eef4f8;
    }
    .online-dot{
        display:inline-block;
        width:11px;
        height:11px;
        border-radius:50%;
        background:#b8b8b8;
        margin-left:6px;
    }
    .online-dot.online{
        background:#19a34a;
        box-shadow:0 0 0 2px #d8f4e1;
    }
    @media(max-width:800px){
        #adminMessenger{grid-template-columns:1fr !important;}
        #adminEmployeeList{display:flex;overflow-x:auto;gap:8px;}
        .admin-employee-item{min-width:210px;}
    }
    </style>

    <script>
    (function(){
        const list=document.getElementById("adminEmployeeList");
        const header=document.getElementById("adminChatHeader");
        const box=document.getElementById("adminChatMessages");
        const form=document.getElementById("adminChatForm");
        const input=document.getElementById("adminChatInput");
        if(!list||!header||!box||!form||!input){return;}

        let selected=null;
        let lastCount=-1;

        function esc(v){
            return String(v||"")
                .replace(/&/g,"&amp;")
                .replace(/</g,"&lt;")
                .replace(/>/g,"&gt;")
                .replace(/"/g,"&quot;")
                .replace(/'/g,"&#039;");
        }

        function renderEmployees(employees){

            if(!employees.length){
                list.innerHTML='<div class="empty">لا يوجد موظفون مسجلون.</div>';
                return;
            }

            list.innerHTML=employees.map(function(e){
                const on=e.online;
                return '<a class="admin-employee-item '+
                    (Number(selected)===Number(e.id)?"selected":"")+
                    '" href="/admin/employee-chat/'+Number(e.id)+'">'+
                    '<span class="online-dot '+(on?"online":"")+'"></span>'+
                    '<strong style="color:#123b5d !important;font-size:18px;">'+
                    esc(e.name)+
                    '</strong>'+
                    '<div style="font-size:14px;color:#555 !important;">'+
                    esc(e.department)+(e.job?" - "+esc(e.job):"")+
                    '</div>'+
                    '<div style="font-size:13px;color:'+
                    (on?"#16833c":"#777")+' !important;">'+
                    (on?"● متصل الآن":"○ غير متصل")+
                    '</div></a>';
            }).join("");
        }

        async function loadEmployees(){
            try{
                const response=await fetch(
                    "/api/admin/employee-status",
                    {cache:"no-store"}
                );
                const data=await response.json();
                if(data.ok){renderEmployees(data.employees||[]);}
            }catch(e){}
        }

        window.openAdminEmployeeChat=async function(employeeId){
            selected=Number(employeeId);
            lastCount=-1;
            await loadChat();

            const chatPanel=document.getElementById("adminChatHeader");
            if(chatPanel){
                chatPanel.scrollIntoView({
                    behavior:"smooth",
                    block:"start"
                });
            }
        };

        async function loadChat(){
            if(!selected){return;}

            try{
                const response=await fetch(
                    "/api/admin/direct-chat/"+selected,
                    {cache:"no-store"}
                );
                const data=await response.json();
                if(!data.ok){return;}

                const e=data.employee;

                header.innerHTML=
                    '<span class="online-dot '+(e.online?"online":"")+'"></span>'+
                    '<strong>'+esc(e.name)+'</strong> '+
                    '<span style="font-size:14px;color:'+
                    (e.online?"#16833c":"#888")+
                    ';">'+(e.online?"متصل الآن":"غير متصل")+
                    '</span>';

                const messages=data.messages||[];

                if(messages.length!==lastCount){

                    box.innerHTML=messages.length
                        ?messages.map(function(m){
                            const mine=m.sender_role==="admin";
                            return '<div style="display:flex;justify-content:'+
                                (mine?"flex-start":"flex-end")+
                                ';margin:8px 0;"><div style="max-width:82%;padding:10px 13px;border-radius:14px;background:'+
                                (mine?"#123b5d":"#e9eef3")+
                                ';color:'+(mine?"#fff":"#222")+
                                ';"><div>'+esc(m.body)+
                                '</div><small style="opacity:.75;">'+
                                esc(m.created_at)+
                                '</small></div></div>';
                        }).join("")
                        :'<div class="empty">لا توجد رسائل بعد. ابدأ المحادثة.</div>';

                    box.scrollTop=box.scrollHeight;
                    lastCount=messages.length;
                }

                form.style.display="block";

            }catch(e){}
        }

        form.addEventListener("submit",async function(event){
            event.preventDefault();

            if(!selected){return;}

            const body=input.value.trim();
            if(!body){return;}

            input.disabled=true;

            try{
                const response=await fetch(
                    "/api/admin/direct-chat/"+selected,
                    {
                        method:"POST",
                        headers:{"Content-Type":"application/json"},
                        body:JSON.stringify({body:body})
                    }
                );

                const data=await response.json();

                if(data.ok){
                    input.value="";
                    lastCount=-1;
                    await loadChat();
                }else{
                    alert(data.message||"تعذر إرسال الرسالة.");
                }

            }catch(e){

                alert("تعذر الاتصال بالخادم.");

            }finally{

                input.disabled=false;
                input.focus();
            }
        });

        loadEmployees();
        setInterval(loadEmployees,5000);
        setInterval(loadChat,3000);
    })();
    </script>
    """

    return page("رسائل الموظفين",body)


# ============================================================
# استبانة الاحتياج التدريبي للموظف
# ============================================================

@app.route(
    "/training-needs",
    methods=["GET", "POST"]
)
@emp_required
def training_needs():

    employee_id = session.get(
        "employee_id"
    )

    employee = q(
        """
        SELECT *
        FROM employees
        WHERE id=?
        """,
        (employee_id,),
        one=True
    )

    if not employee:

        session.clear()

        return redirect(
            url_for("employee_login")
        )

    if request.method == "POST":

        saved_count = 0

        course_names = request.form.getlist(
            "course_name"
        )

        priorities = request.form.getlist(
            "priority"
        )

        reasons = request.form.getlist(
            "reason"
        )

        notes = request.form.getlist(
            "notes"
        )

        for index, course_name in enumerate(
            course_names
        ):

            course_name = course_name.strip()

            if not course_name:
                continue

            priority = ""

            reason = ""

            note = ""

            if index < len(priorities):
                priority = priorities[index].strip()

            if index < len(reasons):
                reason = reasons[index].strip()

            if index < len(notes):
                note = notes[index].strip()

            q(
                """
                INSERT INTO training_needs(
                    employee_id,
                    course_name,
                    priority,
                    reason,
                    notes,
                    status,
                    created_at
                )
                VALUES(
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?,
                    ?
                )
                """,
                (
                    employee_id,
                    course_name,
                    priority,
                    reason,
                    note,
                    "جديد",
                    datetime.now().strftime(
                        "%Y-%m-%d %H:%M"
                    )
                ),
                commit=True
            )

            saved_count += 1

        if saved_count > 0:

            flash(
                "تم إرسال استبانة الاحتياج التدريبي بنجاح"
            )

        else:

            flash(
                "يرجى إدخال دورة تدريبية واحدة على الأقل"
            )

        return redirect(
            url_for("training_needs")
        )

    rows = q(
        """
        SELECT *
        FROM training_needs
        WHERE employee_id=?
        ORDER BY id DESC
        """,
        (employee_id,)
    )

    form = """
    <div class="card">

        <h3>
            استبانة تحديد الاحتياج التدريبي
        </h3>

        <p>
            يرجى كتابة الدورات التدريبية التي تحتاجها،
            وتحديد الأولوية وسبب الاحتياج لكل دورة.
        </p>

    </div>

    <form method="post">

        <div class="form">

            <h3>
                الدورة الأولى
            </h3>

            <input
                name="course_name"
                placeholder="اسم الدورة التدريبية المطلوبة"
            >

            <select name="priority">

                <option value="">
                    اختر الأولوية
                </option>

                <option value="عالية">
                    عالية
                </option>

                <option value="متوسطة">
                    متوسطة
                </option>

                <option value="منخفضة">
                    منخفضة
                </option>

            </select>

            <textarea
                name="reason"
                rows="3"
                placeholder="سبب الاحتياج لهذه الدورة"
            ></textarea>

            <textarea
                name="notes"
                rows="2"
                placeholder="ملاحظات إضافية"
            ></textarea>

        </div>

        <div class="form">

            <h3>
                الدورة الثانية
            </h3>

            <input
                name="course_name"
                placeholder="اسم الدورة التدريبية المطلوبة"
            >

            <select name="priority">

                <option value="">
                    اختر الأولوية
                </option>

                <option value="عالية">
                    عالية
                </option>

                <option value="متوسطة">
                    متوسطة
                </option>

                <option value="منخفضة">
                    منخفضة
                </option>

            </select>

            <textarea
                name="reason"
                rows="3"
                placeholder="سبب الاحتياج لهذه الدورة"
            ></textarea>

            <textarea
                name="notes"
                rows="2"
                placeholder="ملاحظات إضافية"
            ></textarea>

        </div>

        <div class="form">

            <h3>
                الدورة الثالثة
            </h3>

            <input
                name="course_name"
                placeholder="اسم الدورة التدريبية المطلوبة"
            >

            <select name="priority">

                <option value="">
                    اختر الأولوية
                </option>

                <option value="عالية">
                    عالية
                </option>

                <option value="متوسطة">
                    متوسطة
                </option>

                <option value="منخفضة">
                    منخفضة
                </option>

            </select>

            <textarea
                name="reason"
                rows="3"
                placeholder="سبب الاحتياج لهذه الدورة"
            ></textarea>

            <textarea
                name="notes"
                rows="2"
                placeholder="ملاحظات إضافية"
            ></textarea>

        </div>

        <div class="form">

            <h3>
                الدورة الرابعة
            </h3>

            <input
                name="course_name"
                placeholder="اسم الدورة التدريبية المطلوبة"
            >

            <select name="priority">

                <option value="">
                    اختر الأولوية
                </option>

                <option value="عالية">
                    عالية
                </option>

                <option value="متوسطة">
                    متوسطة
                </option>

                <option value="منخفضة">
                    منخفضة
                </option>

            </select>

            <textarea
                name="reason"
                rows="3"
                placeholder="سبب الاحتياج لهذه الدورة"
            ></textarea>

            <textarea
                name="notes"
                rows="2"
                placeholder="ملاحظات إضافية"
            ></textarea>

        </div>

        <div class="form">

            <h3>
                الدورة الخامسة
            </h3>

            <input
                name="course_name"
                placeholder="اسم الدورة التدريبية المطلوبة"
            >

            <select name="priority">

                <option value="">
                    اختر الأولوية
                </option>

                <option value="عالية">
                    عالية
                </option>

                <option value="متوسطة">
                    متوسطة
                </option>

                <option value="منخفضة">
                    منخفضة
                </option>

            </select>

            <textarea
                name="reason"
                rows="3"
                placeholder="سبب الاحتياج لهذه الدورة"
            ></textarea>

            <textarea
                name="notes"
                rows="2"
                placeholder="ملاحظات إضافية"
            ></textarea>

        </div>

        <button type="submit">
            إرسال الاستبانة
        </button>

    </form>
    """

    previous = """
    <h3>
        طلبات التدريب السابقة
    </h3>

    <table>

        <tr>
            <th>الدورة المطلوبة</th>
            <th>الأولوية</th>
            <th>سبب الاحتياج</th>
            <th>الملاحظات</th>
            <th>الحالة</th>
            <th>التاريخ</th>
        </tr>
    """

    if rows:

        for row in rows:

            previous += f"""
            <tr>

                <td>
                    {row["course_name"]}
                </td>

                <td>
                    {row["priority"] or ""}
                </td>

                <td>
                    {row["reason"] or ""}
                </td>

                <td>
                    {row["notes"] or ""}
                </td>

                <td>
                    {row["status"] or "جديد"}
                </td>

                <td>
                    {row["created_at"]}
                </td>

            </tr>
            """

    else:

        previous += """
        <tr>

            <td colspan="6">
                لم يتم إرسال أي احتياج تدريبي حتى الآن.
            </td>

        </tr>
        """

    previous += "</table>"

    return page(
        "استبانة الاحتياج التدريبي",
        form + previous
    )


# ============================================================
# إدارة استبانة الاحتياج التدريبي للمدير
# ============================================================

@app.route(
    "/training-needs/admin",
    methods=["GET", "POST"]
)
@admin_required
def admin_training_needs():

    if request.method == "POST":

        need_id = request.form.get(
            "need_id",
            ""
        ).strip()

        status = request.form.get(
            "status",
            "جديد"
        ).strip()

        allowed_statuses = [
            "جديد",
            "قيد الدراسة",
            "معتمد",
            "غير معتمد"
        ]

        if (
            need_id
            and status in allowed_statuses
        ):

            q(
                """
                UPDATE training_needs
                SET status=?
                WHERE id=?
                """,
                (
                    status,
                    need_id
                ),
                commit=True
            )

            flash(
                "تم تحديث حالة طلب التدريب"
            )

        else:

            flash(
                "بيانات تحديث الحالة غير صحيحة"
            )

        return redirect(
            url_for("admin_training_needs")
        )

    rows = q(
        """
        SELECT
            t.*,
            e.name AS employee,
            e.department AS department,
            e.job AS job
        FROM training_needs t
        JOIN employees e
            ON e.id = t.employee_id
        ORDER BY t.id DESC
        """
    )

    table = """
    <div class="card">

        <h3>
            استبانة الاحتياج التدريبي للموظفين
        </h3>

        <p>
            من خلال هذه الصفحة يمكن للإدارة الاطلاع
            على الدورات التي طلبها الموظفون ومراجعة
            الاحتياجات التدريبية وتحديث حالة كل طلب.
        </p>
    </div>

    <table>

        <tr>

            <th>الموظف</th>
            <th>الإدارة</th>
            <th>المسمى الوظيفي</th>
            <th>الدورة المطلوبة</th>
            <th>الأولوية</th>
            <th>سبب الاحتياج</th>
            <th>الملاحظات</th>
            <th>الحالة</th>
            <th>التاريخ</th>
            <th>تحديث الحالة</th>

        </tr>
    """

    if rows:

        for row in rows:

            current_status = (
                row["status"]
                or "جديد"
            )

            selected_new = (
                "selected"
                if current_status == "جديد"
                else ""
            )

            selected_study = (
                "selected"
                if current_status == "قيد الدراسة"
                else ""
            )

            selected_approved = (
                "selected"
                if current_status == "معتمد"
                else ""
            )

            selected_rejected = (
                "selected"
                if current_status == "غير معتمد"
                else ""
            )

            table += f"""
            <tr>

                <td>
                    {row["employee"]}
                </td>

                <td>
                    {row["department"] or ""}
                </td>

                <td>
                    {row["job"] or ""}
                </td>

                <td>
                    {row["course_name"]}
                </td>

                <td>
                    {row["priority"] or ""}
                </td>

                <td>
                    {row["reason"] or ""}
                </td>

                <td>
                    {row["notes"] or ""}
                </td>

                <td>
                    {current_status}
                </td>

                <td>
                    {row["created_at"]}
                </td>

                <td>

                    <form method="post">

                        <input
                            type="hidden"
                            name="need_id"
                            value="{row["id"]}"
                        >

                        <select name="status">

                            <option
                                value="جديد"
                                {selected_new}
                            >
                                جديد
                            </option>

                            <option
                                value="قيد الدراسة"
                                {selected_study}
                            >
                                قيد الدراسة
                            </option>

                            <option
                                value="معتمد"
                                {selected_approved}
                            >
                                معتمد
                            </option>

                            <option
                                value="غير معتمد"
                                {selected_rejected}
                            >
                                غير معتمد
                            </option>

                        </select>

                        <button type="submit">
                            تحديث
                        </button>

                    </form>

                </td>

            </tr>
            """

    else:

        table += """
        <tr>

            <td colspan="10">
                لا توجد طلبات احتياج تدريبي حتى الآن.
            </td>

        </tr>
        """

    table += "</table>"

    return page(
        "إدارة الاحتياجات التدريبية",
        table
    )



# ============================================================
# تقييمات الموظفين: أدوات مساعدة
# ============================================================

def _parse_course_date(value):

    if not value:
        return None

    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except Exception:
        return None


def _rating_options(selected=""):

    options = ""

    for value in ["ممتاز", "جيد جداً", "جيد", "مقبول", "ضعيف"]:
        selected_html = " selected" if value == selected else ""
        options += f'<option value="{value}"{selected_html}>{value}</option>'

    return options


def _score_rating(score):

    if score is None:
        return ""

    try:
        score = int(score)
    except Exception:
        return ""

    if score >= 90:
        return "ممتاز"
    if score >= 80:
        return "جيد جداً"
    if score >= 70:
        return "جيد"
    if score >= 60:
        return "مقبول"
    return "ضعيف"


# ============================================================
# تقييمات الموظف في بوابته
# ============================================================

@app.route("/employee/evaluations", methods=["GET", "POST"])
@emp_required
def employee_evaluations():

    employee_id = session.get("employee_id")

    employee = q(
        "SELECT * FROM employees WHERE id=?",
        (employee_id,),
        one=True
    )

    if not employee:
        session.clear()
        return redirect(url_for("employee_login"))

    # إنشاء سجل التقييم تلقائياً لكل دورة تمت الموافقة على تسجيل الموظف فيها.
    approved_courses = q(
        """
        SELECT c.*
        FROM courses c
        JOIN course_registrations cr ON cr.course_id=c.id
        WHERE cr.employee_id=?
        AND cr.status='approved'
        ORDER BY c.id DESC
        """,
        (employee_id,)
    )

    for course in approved_courses:
        q(
            """
            INSERT INTO training_evaluations(employee_id, course_id)
            VALUES(?, ?)
            ON CONFLICT(employee_id, course_id) DO NOTHING
            """,
            (employee_id, course["id"]),
            commit=True
        )

    # التقييم القبلي
    if request.method == "POST" and request.form.get("action") == "pre":

        course_id = request.form.get("course_id", "").strip()
        course = q("SELECT * FROM courses WHERE id=?", (course_id,), one=True)

        if not course:
            flash("الدورة المطلوبة غير موجودة.")
            return redirect(url_for("employee_evaluations"))

        registration = q(
            """
            SELECT id FROM course_registrations
            WHERE employee_id=? AND course_id=? AND status='approved'
            """,
            (employee_id, course_id),
            one=True
        )

        if not registration:
            flash("لا يمكنك تقييم دورة لم تتم الموافقة على تسجيلك فيها.")
            return redirect(url_for("employee_evaluations"))

        start_date = _parse_course_date(course["start_date"])
        if start_date and date.today() > start_date:
            flash("التقييم القبلي مخصص لما قبل بدء الدورة.")
            return redirect(url_for("employee_evaluations"))

        q(
            """
            UPDATE training_evaluations SET
                pre_completed_at=?,
                pre_current_knowledge=?,
                pre_experience=?,
                pre_confidence=?,
                pre_expectations=?,
                pre_goals=?,
                pre_needs=?
            WHERE employee_id=? AND course_id=?
            """,
            (
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                request.form.get("pre_current_knowledge", "").strip(),
                request.form.get("pre_experience", "").strip(),
                request.form.get("pre_confidence", "").strip(),
                request.form.get("pre_expectations", "").strip(),
                request.form.get("pre_goals", "").strip(),
                request.form.get("pre_needs", "").strip(),
                employee_id,
                course_id
            ),
            commit=True
        )

        flash(f"تم إرسال التقييم القبلي لدورة «{course['title']}» بنجاح.")
        return redirect(url_for("employee_evaluations"))

    # التقييم البعدي للموظف، ويشمل أيضاً تقييمه الذاتي لعناصر التقييم التي سيستخدمها المدير لاحقاً.
    if request.method == "POST" and request.form.get("action") == "post":

        course_id = request.form.get("course_id", "").strip()
        course = q("SELECT * FROM courses WHERE id=?", (course_id,), one=True)

        if not course:
            flash("الدورة المطلوبة غير موجودة.")
            return redirect(url_for("employee_evaluations"))

        registration = q(
            """
            SELECT id FROM course_registrations
            WHERE employee_id=? AND course_id=? AND status='approved'
            """,
            (employee_id, course_id),
            one=True
        )

        if not registration:
            flash("لا يمكنك تقييم دورة لم تتم الموافقة على تسجيلك فيها.")
            return redirect(url_for("employee_evaluations"))

        end_date = _parse_course_date(course["end_date"])
        if end_date and date.today() < end_date:
            flash("لا يمكن إرسال التقييم البعدي قبل انتهاء الدورة.")
            return redirect(url_for("employee_evaluations"))

        evaluation = q(
            """
            SELECT pre_completed_at FROM training_evaluations
            WHERE employee_id=? AND course_id=?
            """,
            (employee_id, course_id),
            one=True
        )

        if not evaluation or not evaluation["pre_completed_at"]:
            flash("يرجى إكمال التقييم القبلي أولاً قبل إرسال التقييم البعدي.")
            return redirect(url_for("employee_evaluations"))

        q(
            """
            UPDATE training_evaluations SET
                post_completed_at=?,
                post_learning=?,
                post_application=?,
                post_benefit=?,
                post_confidence=?,
                post_change=?,
                post_strengths=?,
                post_challenges=?,
                post_recommendations=?,
                post_self_participation=?,
                post_self_comprehension=?,
                post_self_application=?,
                post_self_discipline=?,
                post_self_overall=?
            WHERE employee_id=? AND course_id=?
            """,
            (
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                request.form.get("post_learning", "").strip(),
                request.form.get("post_application", "").strip(),
                request.form.get("post_benefit", "").strip(),
                request.form.get("post_confidence", "").strip(),
                request.form.get("post_change", "").strip(),
                request.form.get("post_strengths", "").strip(),
                request.form.get("post_challenges", "").strip(),
                request.form.get("post_recommendations", "").strip(),
                request.form.get("post_self_participation", "").strip(),
                request.form.get("post_self_comprehension", "").strip(),
                request.form.get("post_self_application", "").strip(),
                request.form.get("post_self_discipline", "").strip(),
                request.form.get("post_self_overall", "").strip(),
                employee_id,
                course_id
            ),
            commit=True
        )

        flash(f"تم إرسال التقييم البعدي لدورة «{course['title']}» إلى الإدارة للمراجعة والتقييم النهائي.")
        return redirect(url_for("employee_evaluations"))

    rows = q(
        """
        SELECT
            te.*,
            c.title,
            c.start_date,
            c.end_date
        FROM training_evaluations te
        JOIN courses c ON c.id=te.course_id
        WHERE te.employee_id=?
        ORDER BY c.id DESC
        """,
        (employee_id,)
    )

    html = """
    <div class="card">
        <h2>تقييماتي قبل وبعد الدورات</h2>
        <p>
            التقييم القبلي يعبأ قبل دخول الدورة، والتقييم البعدي يعبأ بعد انتهاء الدورة.
            بعد إرسال التقييم البعدي يصل إلى الإدارة لاستكمال التقييم النهائي للموظف.
        </p>
    </div>
    """

    if not rows:
        html += '<div class="empty">لا توجد دورات تمت الموافقة على تسجيلك فيها حالياً.</div>'

    for row in rows:
        start_date = _parse_course_date(row["start_date"])
        end_date = _parse_course_date(row["end_date"])
        pre_done = bool(row["pre_completed_at"])
        post_done = bool(row["post_completed_at"])
        manager_done = bool(row["manager_completed_at"])

        html += f"""
        <div class="card">
            <h3>📚 {row['title']}</h3>
            <p><strong>تاريخ البداية:</strong> {row['start_date'] or 'غير محدد'}<br>
            <strong>تاريخ النهاية:</strong> {row['end_date'] or 'غير محدد'}</p>

            <div class="alert" style="background:#eaf0f5;border-right:6px solid #123b5d;">
                <strong>حالة التقييم:</strong><br>
                {'✅ تم إرسال التقييم القبلي.' if pre_done else '⏳ التقييم القبلي لم يُرسل بعد.'}<br>
                {'✅ تم إرسال التقييم البعدي.' if post_done else '⏳ التقييم البعدي لم يُرسل بعد.'}<br>
                {'✅ تم استكمال التقييم النهائي من المدير.' if manager_done else '⏳ التقييم النهائي لدى الإدارة.'}
            </div>
        """

        if not pre_done and (not start_date or date.today() <= start_date):
            html += f"""
            <h3>📝 أولاً: التقييم القبلي</h3>
            <form method="post" class="form">
                <input type="hidden" name="action" value="pre">
                <input type="hidden" name="course_id" value="{row['course_id']}">

                <label>مستوى المعرفة الحالي بالموضوع</label>
                <select name="pre_current_knowledge" required>
                    <option value="">اختر التقييم</option>
                    <option>ممتاز</option><option>جيد جداً</option><option>جيد</option><option>مقبول</option><option>ضعيف</option>
                </select>

                <label>الخبرة السابقة في موضوع الدورة</label>
                <textarea name="pre_experience" placeholder="اذكر خبرتك السابقة"></textarea>

                <label>مدى الثقة في تطبيق المهارات قبل الدورة</label>
                <select name="pre_confidence" required>
                    <option value="">اختر المستوى</option>
                    <option>مرتفعة جداً</option><option>مرتفعة</option><option>متوسطة</option><option>منخفضة</option><option>منخفضة جداً</option>
                </select>

                <label>ما الذي تتوقع الاستفادة منه؟</label>
                <textarea name="pre_expectations" required></textarea>

                <label>أهدافك من حضور الدورة</label>
                <textarea name="pre_goals" required></textarea>

                <label>ما المهارات أو الجوانب التي تحتاج إلى تطويرها؟</label>
                <textarea name="pre_needs"></textarea>

                <button type="submit">إرسال التقييم القبلي</button>
            </form>
            """
        elif not pre_done:
            html += '<div class="alert">انتهى موعد التقييم القبلي لهذه الدورة، ولم يتم إرساله.</div>'

        if pre_done and not post_done and (not end_date or date.today() >= end_date):
            html += f"""
            <h3>📋 ثانياً: التقييم البعدي بعد انتهاء الدورة</h3>
            <form method="post" class="form">
                <input type="hidden" name="action" value="post">
                <input type="hidden" name="course_id" value="{row['course_id']}">

                <label>ماذا تعلمت أو اكتسبت من الدورة؟</label>
                <textarea name="post_learning" required></textarea>

                <label>مدى قدرتك على تطبيق ما تعلمته</label>
                <select name="post_application" required>
                    <option value="">اختر المستوى</option>
                    <option>ممتاز</option><option>جيد جداً</option><option>جيد</option><option>مقبول</option><option>ضعيف</option>
                </select>

                <label>مدى الاستفادة من الدورة</label>
                <select name="post_benefit" required>
                    <option value="">اختر المستوى</option>
                    <option>ممتاز</option><option>جيد جداً</option><option>جيد</option><option>مقبول</option><option>ضعيف</option>
                </select>

                <label>مستوى الثقة في تطبيق المهارات بعد الدورة</label>
                <select name="post_confidence" required>
                    <option value="">اختر المستوى</option>
                    <option>مرتفعة جداً</option><option>مرتفعة</option><option>متوسطة</option><option>منخفضة</option><option>منخفضة جداً</option>
                </select>

                <label>ما التغيير الذي طرأ على مستواك مقارنة بما قبل الدورة؟</label>
                <textarea name="post_change" required></textarea>

                <label>نقاط القوة ومستوى الاستفادة</label>
                <textarea name="post_strengths" required></textarea>

                <label>التحديات أو الجوانب التي ما زالت تحتاج إلى تطوير</label>
                <textarea name="post_challenges"></textarea>

                <label>ملاحظات وتوصيات</label>
                <textarea name="post_recommendations"></textarea>

                <h3>📊 التقييم الذاتي لعناصر التقييم التي سيعتمد عليها المدير</h3>
                <p>هذه الإجابات تمثل تقييمك الذاتي، وستظهر للمدير مع التقييم البعدي ليقوم بالتقييم النهائي.</p>

                <label>المشاركة والتفاعل</label>
                <select name="post_self_participation" required>{_rating_options()}</select>

                <label>استيعاب محتوى الدورة</label>
                <select name="post_self_comprehension" required>{_rating_options()}</select>

                <label>القدرة على تطبيق التدريب</label>
                <select name="post_self_application" required>{_rating_options()}</select>

                <label>الالتزام والانضباط</label>
                <select name="post_self_discipline" required>{_rating_options()}</select>

                <label>التقييم الذاتي العام من 100</label>
                <input type="number" name="post_self_overall" min="0" max="100" required placeholder="من 100">

                <button type="submit">إرسال التقييم البعدي إلى الإدارة</button>
            </form>
            """
        elif pre_done and not post_done:
            html += '<div class="alert">سيظهر التقييم البعدي بعد انتهاء الدورة.</div>'

        if post_done:
            html += f"""
            <div class="card" style="background:#f8fafc;">
                <h3>📨 تم إرسال التقييم البعدي</h3>
                <p>تم إرسال التقييم البعدي والتقييم الذاتي إلى الإدارة لاستكمال التقييم النهائي.</p>
                <p><strong>التقييم الذاتي العام:</strong> {row['post_self_overall'] or 'غير محدد'} / 100</p>
            </div>
            """

        if manager_done:
            html += f"""
            <div class="alert" style="background:#e9f7ef;border-right:6px solid #2f6f3e;">
                <strong>النتيجة النهائية من المدير:</strong> {row['manager_overall'] or '—'} / 100
                — {row['manager_rating'] or '—'}
            </div>
            """

        html += "</div>"

    return page("تقييماتي قبل وبعد الدورات", html)


# ============================================================
# إدارة التقييمات لدى المدير
# ============================================================

@app.route("/admin/evaluations")
@admin_required
def admin_evaluations():

    rows = q(
        """
        SELECT
            te.*,
            e.name AS employee_name,
            e.department,
            e.job,
            c.title AS course_title,
            c.start_date,
            c.end_date
        FROM training_evaluations te
        JOIN employees e ON e.id=te.employee_id
        JOIN courses c ON c.id=te.course_id
        ORDER BY te.id DESC
        """
    )

    pending_post = sum(1 for r in rows if r["post_completed_at"] and not r["manager_completed_at"])

    html = f"""
    <div class="card">
        <h2>📊 تقييم الموظفين قبل وبعد الدورات</h2>
        <p>هنا تصل التقييمات القبلية والبعدية التي عبأها الموظفون، ثم تستكمل التقييم النهائي من المدير.</p>
        <div class="alert">التقييمات البعدية بانتظار تقييم المدير النهائي: <strong>{pending_post}</strong></div>
    </div>
    """

    if not rows:
        html += '<div class="empty">لا توجد تقييمات حتى الآن.</div>'
        return page("تقييم الموظفين", html)

    table = """
    <table>
        <tr>
            <th>الموظف</th>
            <th>الدورة</th>
            <th>القبلي</th>
            <th>البعدي</th>
            <th>التقييم النهائي</th>
            <th>الإجراء</th>
        </tr>
    """

    for row in rows:
        pre = "✅ مكتمل" if row["pre_completed_at"] else "⏳ لم يُرسل"
        post = "✅ مكتمل" if row["post_completed_at"] else "⏳ لم يُرسل"
        final = (f"{row['manager_overall']} / 100 — {row['manager_rating'] or ''}" if row["manager_completed_at"] else "⏳ بانتظار المدير")
        table += f"""
        <tr>
            <td>{row['employee_name']}</td>
            <td>{row['course_title']}</td>
            <td>{pre}</td>
            <td>{post}</td>
            <td>{final}</td>
            <td><a class="btn" href="/admin/evaluations/{row['id']}">فتح التقييم</a></td>
        </tr>
        """

    table += "</table>"
    return page("تقييم الموظفين", html + table)


@app.route("/admin/evaluations/<int:evaluation_id>", methods=["GET", "POST"])
@admin_required
def admin_evaluation_detail(evaluation_id):

    row = q(
        """
        SELECT
            te.*,
            e.name AS employee_name,
            e.department,
            e.job,
            c.title AS course_title,
            c.start_date,
            c.end_date
        FROM training_evaluations te
        JOIN employees e ON e.id=te.employee_id
        JOIN courses c ON c.id=te.course_id
        WHERE te.id=?
        """,
        (evaluation_id,),
        one=True
    )

    if not row:
        flash("التقييم المطلوب غير موجود.")
        return redirect(url_for("admin_evaluations"))

    if request.method == "POST":
        overall_raw = request.form.get("manager_overall", "").strip()
        try:
            overall = int(overall_raw)
        except Exception:
            overall = -1

        if overall < 0 or overall > 100:
            flash("يجب أن يكون التقييم النهائي من 0 إلى 100.")
            return redirect(url_for("admin_evaluation_detail", evaluation_id=evaluation_id))

        q(
            """
            UPDATE training_evaluations SET
                manager_completed_at=?,
                manager_attendance=?,
                manager_participation=?,
                manager_comprehension=?,
                manager_application=?,
                manager_discipline=?,
                manager_overall=?,
                manager_rating=?,
                manager_notes=?
            WHERE id=?
            """,
            (
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                request.form.get("manager_attendance", "").strip(),
                request.form.get("manager_participation", "").strip(),
                request.form.get("manager_comprehension", "").strip(),
                request.form.get("manager_application", "").strip(),
                request.form.get("manager_discipline", "").strip(),
                overall,
                _score_rating(overall),
                request.form.get("manager_notes", "").strip(),
                evaluation_id
            ),
            commit=True
        )

        flash(f"تم حفظ التقييم النهائي للموظف {row['employee_name']} بنجاح.")
        return redirect(url_for("admin_evaluation_detail", evaluation_id=evaluation_id))

    def val(name):
        return row[name] or ""

    html = f"""
    <div class="card">
        <h2>تقييم الموظف: {row['employee_name']}</h2>
        <p><strong>الإدارة:</strong> {row['department'] or '—'}<br>
        <strong>المسمى الوظيفي:</strong> {row['job'] or '—'}<br>
        <strong>الدورة:</strong> {row['course_title']}</p>
    </div>

    <div class="card">
        <h2>📝 التقييم القبلي الذي عبأه الموظف</h2>
        <p><strong>المعرفة الحالية:</strong> {val('pre_current_knowledge') or '—'}</p>
        <p><strong>الخبرة السابقة:</strong><br>{val('pre_experience') or '—'}</p>
        <p><strong>الثقة قبل الدورة:</strong> {val('pre_confidence') or '—'}</p>
        <p><strong>التوقعات:</strong><br>{val('pre_expectations') or '—'}</p>
        <p><strong>الأهداف:</strong><br>{val('pre_goals') or '—'}</p>
        <p><strong>الاحتياجات:</strong><br>{val('pre_needs') or '—'}</p>
    </div>

    <div class="card">
        <h2>📋 التقييم البعدي الذي عبأه الموظف</h2>
        <p><strong>ما تعلمه:</strong><br>{val('post_learning') or '—'}</p>
        <p><strong>القدرة على التطبيق:</strong> {val('post_application') or '—'}</p>
        <p><strong>مدى الاستفادة:</strong> {val('post_benefit') or '—'}</p>
        <p><strong>الثقة بعد الدورة:</strong> {val('post_confidence') or '—'}</p>
        <p><strong>التغيير مقارنة بما قبل الدورة:</strong><br>{val('post_change') or '—'}</p>
        <p><strong>نقاط القوة ومستوى الاستفادة:</strong><br>{val('post_strengths') or '—'}</p>
        <p><strong>التحديات:</strong><br>{val('post_challenges') or '—'}</p>
        <p><strong>الملاحظات والتوصيات:</strong><br>{val('post_recommendations') or '—'}</p>

        <h3>التقييم الذاتي للموظف لعناصر تقييم المدير</h3>
        <p>المشاركة والتفاعل: <strong>{val('post_self_participation') or '—'}</strong></p>
        <p>استيعاب محتوى الدورة: <strong>{val('post_self_comprehension') or '—'}</strong></p>
        <p>القدرة على تطبيق التدريب: <strong>{val('post_self_application') or '—'}</strong></p>
        <p>الالتزام والانضباط: <strong>{val('post_self_discipline') or '—'}</strong></p>
        <p>التقييم الذاتي العام: <strong>{val('post_self_overall') or '—'} / 100</strong></p>
    </div>

    <div class="card">
        <h2>👨‍💼 التقييم النهائي للمدير</h2>
        <p>راجع إجابات الموظف في التقييم القبلي والبعدي، ثم أكمل تقييمك النهائي أدناه.</p>
        <form method="post" class="form">
            <label>الحضور والانتظام</label>
            <select name="manager_attendance" required>{_rating_options(val('manager_attendance'))}</select>

            <label>المشاركة والتفاعل</label>
            <select name="manager_participation" required>{_rating_options(val('manager_participation'))}</select>

            <label>استيعاب محتوى الدورة</label>
            <select name="manager_comprehension" required>{_rating_options(val('manager_comprehension'))}</select>

            <label>القدرة على تطبيق التدريب</label>
            <select name="manager_application" required>{_rating_options(val('manager_application'))}</select>

            <label>الالتزام والانضباط</label>
            <select name="manager_discipline" required>{_rating_options(val('manager_discipline'))}</select>

            <label>التقييم النهائي من 100</label>
            <input type="number" name="manager_overall" min="0" max="100" value="{row['manager_overall'] if row['manager_overall'] is not None else ''}" required>

            <label>ملاحظات المدير وتوصياته</label>
            <textarea name="manager_notes">{val('manager_notes')}</textarea>

            <button type="submit">حفظ التقييم النهائي للموظف</button>
        </form>
    </div>

    <a class="btn" href="/admin/evaluations" style="background:#666;margin-top:15px;">↩️ العودة إلى تقييمات الموظفين</a>
    """

    return page("التقييم النهائي للموظف", html)


# ============================================================
# بوابة الموظف
# ============================================================

@app.route("/employee")
@emp_required
def employee_portal():

    employee_id = session.get(
        "employee_id"
    )

    employee = q(
        """
        SELECT *
        FROM employees
        WHERE id=?
        """,
        (employee_id,),
        one=True
    )

    if not employee:

        session.clear()

        return redirect(
            url_for("employee_login")
        )

    attendance_rows = q(
        """
        SELECT
            a.*,
            c.title AS course
        FROM attendance a
        JOIN courses c
            ON c.id = a.course_id
        WHERE a.employee_id=?
        ORDER BY a.id DESC
        """,
        (employee_id,)
    )

    message_rows = q(
        """
        SELECT *
        FROM messages
        ORDER BY id DESC
        """
    )

    # جلب تنبيهات الدورات التدريبية الجديدة
    notification_rows = q(
        """
        SELECT *
        FROM notifications
        ORDER BY id DESC
        LIMIT 10
        """
    )

    # جلب الدورات التدريبية المتاحة للموظف وحالة تسجيله فيها
    course_rows = q(
        """
        SELECT
            c.*,
            (
                SELECT COUNT(*)
                FROM course_registrations cr_count
                WHERE cr_count.course_id=c.id
                AND cr_count.status='approved'
            ) AS registered_count,
            (
                SELECT cr_status.status
                FROM course_registrations cr_status
                WHERE cr_status.course_id=c.id
                AND cr_status.employee_id=?
                LIMIT 1
            ) AS registration_status
        FROM courses c
        ORDER BY c.id DESC
        """,
        (employee_id,)
    )

    attendance_table = """
    <table>

        <tr>
            <th>الدورة</th>
            <th>الحالة</th>
            <th>التاريخ</th>
        </tr>
    """

    if attendance_rows:

        for row in attendance_rows:

            attendance_table += f"""
            <tr>

                <td>
                    {row["course"]}
                </td>

                <td>
                    {row["status"]}
                </td>

                <td>
                    {row["date"]}
                </td>

            </tr>
            """

    else:

        attendance_table += """
        <tr>

            <td colspan="3">
                لا توجد سجلات حضور حتى الآن.
            </td>

        </tr>
        """

    attendance_table += "</table>"

    messages_html = ""

    if message_rows:

        for message in message_rows:

            messages_html += f"""
            <div class="card">

                <h3>
                    {message["title"]}
                </h3>

                <p>
                    {message["body"]}
                </p>

                <small>
                    {message["created_at"]}
                </small>

            </div>
            """

    else:

        messages_html = """
        <div class="empty">
            لا توجد تعاميم حالياً.
        </div>
        """

    # تنبيهات الدورات التدريبية الجديدة
    notifications_html = ""

    if notification_rows:

        for notification in notification_rows:

            notifications_html += f"""
            <div
                class="alert"
                style="background:#eaf0f5;border-right:6px solid #123b5d;"
            >

                <strong>
                    {notification["title"]}
                </strong>

                <br>

                {notification["body"]}

                <br>

                <small>
                    {notification["created_at"]}
                </small>

            </div>
            """

    else:

        notifications_html = """
        <div class="empty">
            لا توجد دورات تدريبية جديدة حالياً.
        </div>
        """

    # الدورات التدريبية والتسجيل فيها
    courses_html = """
    <h3 id="available-courses">📚 الدورات المتوفرة</h3>

    <div class="card">
        <p>
            يمكنك الاطلاع على بيانات كل دورة ثم التسجيل فيها مباشرة.
            بعد التسجيل ستظهر لك حالة التسجيل ويمكنك إلغاء التسجيل عند الحاجة.
        </p>
    </div>
    """
    if course_rows:

        for course in course_rows:

            registered_count = int(
                course["registered_count"] or 0
            )

            seats = int(
                course["seats"] or 0
            )

            registration_status = (
                course["registration_status"]
                or ""
            )

            if registration_status == "approved":

                # بعد اعتماد التسجيل يصبح التقييم القبلي والبعدي متاحاً للموظف تلقائياً.
                q(
                    """
                    INSERT INTO training_evaluations(employee_id, course_id)
                    VALUES(?, ?)
                    ON CONFLICT(employee_id, course_id) DO NOTHING
                    """,
                    (employee_id, course["id"]),
                    commit=True
                )

                action_html = f"""
                <div
                    class="alert"
                    style="background:#e9f7ef;border-right:6px solid #2f6f3e;"
                >
                    ✅ تمت الموافقة على تسجيلك في هذه الدورة.
                    <br>
                    📝 التقييم القبلي والبعدي متاحان لك من هنا.
                </div>

                <a
                    class="btn"
                    href="/employee/evaluations"
                    style="background:#2f6f3e;"
                >
                    📝 فتح التقييم القبلي والبعدي
                </a>

                <form
                    method="post"
                    action="/courses/unregister/{course["id"]}"
                    onsubmit="return confirm('هل أنت متأكد من إلغاء تسجيلك في هذه الدورة؟');"
                >
                    <button
                        type="submit"
                        style="background:#b42318;"
                    >
                        إلغاء التسجيل
                    </button>
                </form>
                """

            elif registration_status == "pending":

                action_html = """
                <div
                    class="alert"
                    style="background:#fff8e1;border-right:6px solid #d18b00;"
                >
                    ⏳ تم إرسال طلب التسجيل إلى المدير، وبانتظار الموافقة.
                </div>
                """

            elif registration_status == "rejected":

                action_html = f"""
                <div
                    class="alert"
                    style="background:#fff1f0;border-right:6px solid #b42318;"
                >
                    ❌ تم رفض طلب تسجيلك في هذه الدورة.
                </div>

                <form
                    method="post"
                    action="/courses/register/{course["id"]}"
                >
                    <button
                        type="submit"
                        style="background:#2f6f3e;"
                    >
                        📝 إعادة طلب التسجيل
                    </button>
                </form>
                """

            elif seats > 0 and registered_count >= seats:

                action_html = """
                <div
                    class="alert"
                    style="background:#fff1f0;border-right:6px solid #b42318;"
                >
                    ❌ اكتمل عدد الدورة المحدد، نتمنى لك التوفيق في دورة أخرى.
                </div>
                """

            else:

                action_html = f"""
                <form
                    method="post"
                    action="/courses/register/{course["id"]}"
                >
                    <button
                        type="submit"
                        style="background:#2f6f3e;"
                    >
                        📝 طلب التسجيل في الدورة
                    </button>
                </form>
                """

            seats_text = (
                str(seats)
                if seats > 0
                else "غير محدد"
            )

            courses_html += f"""
            <div class="card">

                <h3>
                    {course["title"]}
                </h3>

                <p>
                    <strong>المدرب:</strong> {course["trainer"] or "غير محدد"}
                </p>

                <p>
                    <strong>تاريخ البداية:</strong> {course["start_date"] or "غير محدد"}
                    <br>
                    <strong>تاريخ النهاية:</strong> {course["end_date"] or "غير محدد"}
                </p>

                <p>
                    <strong>المكان:</strong> {course["place"] or "غير محدد"}
                    <br>
                    <strong>عدد المقاعد:</strong> {seats_text}
                    <br>
                    <strong>عدد المسجلين:</strong> {registered_count}
                </p>

                {action_html}

            </div>
            """

    else:

        courses_html += """
        <div class="empty">
            لا توجد دورات تدريبية متاحة حالياً.
        </div>
        """

    # جلب تقييمات الموظف بعد الدورات
    evaluation_rows = q(
        """
        SELECT
            v.rating,
            v.attendance_status,
            v.participation,
            v.comprehension,
            v.application,
            v.benefit,
            v.discipline,
            v.final_score,
            v.grade,
            v.strengths,
            v.notes,
            v.created_at,
            c.title AS course_title
        FROM evaluations v
        JOIN courses c ON c.id=v.course_id
        WHERE v.employee_id=?
        ORDER BY v.id DESC
        """,
        (employee_id,)
    )

    evaluations_html = """
    <h3>
        ⭐ تقييماتي بعد الدورات
    </h3>
    """

    if evaluation_rows:
        for evaluation in evaluation_rows:
            evaluations_html += f"""
            <div class="card">
                <h3>{evaluation["course_title"]}</h3>
                <p><strong>الحضور:</strong> {evaluation["attendance_status"] or "غير محدد"}</p>
                <p><strong>المشاركة والتفاعل:</strong> {evaluation["participation"] or ""}/5</p>
                <p><strong>استيعاب محتوى الدورة:</strong> {evaluation["comprehension"] or ""}/5</p>
                <p><strong>القدرة على التطبيق:</strong> {evaluation["application"] or ""}/5</p>
                <p><strong>مدى الاستفادة:</strong> {evaluation["benefit"] or ""}/5</p>
                <p><strong>الالتزام والانضباط:</strong> {evaluation["discipline"] or ""}/5</p>
                <p><strong>التقييم النهائي:</strong> {evaluation["final_score"] if evaluation["final_score"] is not None else ""}/100</p>
                <p><strong>التقدير:</strong> {evaluation["grade"] or ""}</p>
                <p><strong>نقاط القوة / مستوى الاستفادة:</strong> {evaluation["strengths"] or "لا توجد ملاحظات مسجلة."}</p>
                <p><strong>الملاحظات والتوصيات:</strong> {evaluation["notes"] or "لا توجد ملاحظات مسجلة."}</p>
                <small>{evaluation["created_at"]}</small>
            </div>
            """
    else:
        evaluations_html += """
        <div class="empty">
            لا توجد تقييمات مسجلة لك حتى الآن.
        </div>
        """

    employee_name = employee["name"]

    department = (
        employee["department"]
        or ""
    )

    job = (
        employee["job"]
        or ""
    )

    profile = f"""
    <div class="card">

        <h3>
            مرحباً {employee_name}
        </h3>

        <p>
            {department} - {job}
        </p>

        <a
            class="btn"
            href="/training-needs"
        >
            استبانة الاحتياج التدريبي
        </a>

        <a
            class="btn"
            href="/employee#available-courses"
            style="background:#123b5d;"
        >
            📚 الدورات المتوفرة
        </a>

        <a
            class="btn"
            href="/employee/evaluations"
            style="background:#2f6f3e;"
        >
            تقييماتي قبل وبعد الدورات
        </a>

        <a
            class="btn"
            href="/employee/course-attendance"
            style="background:#123b5d;"
        >
            📋 حافظة حضور الدورة
        </a>

        <a
            class="btn"
            href="/employee/messages"
            style="background:#7a4b00;"
        >
            ✉️ مراسلة مدير النظام
        </a>

    </div>
    """

    push_setup_html = """
    <div
        id="pushSetup"
        class="card"
        style="
            border-right:6px solid #16734a;
            background:#f3faf6;
        "
    >
        <h3>🔔 إشعارات التطبيق</h3>
        <p>
            فعّل إشعارات التطبيق ليصلك تنبيه عند نزول دورة جديدة،
            أو تعميم جديد، أو قرب موعد الدورة المسجل بها.
        </p>

        <button
            id="enablePushBtn"
            type="button"
            style="
                background:#16734a;
                color:#fff;
                border:0;
                border-radius:10px;
                padding:12px 18px;
                font-weight:bold;
                cursor:pointer;
            "
        >
            🔔 تفعيل إشعارات التطبيق
        </button>

        <div
            id="pushSetupStatus"
            style="margin-top:8px;font-size:14px;"
        ></div>
    </div>

    <script>
    (function(){

        const box = document.getElementById("pushSetup");
        const button = document.getElementById("enablePushBtn");
        const status = document.getElementById("pushSetupStatus");

        if (!box || !button) {
            return;
        }

        function urlBase64ToUint8Array(base64String) {
            const padding = "=".repeat(
                (4 - base64String.length % 4) % 4
            );

            const base64 = (
                base64String +
                padding
            )
                .replace(/-/g, "+")
                .replace(/_/g, "/");

            const rawData = window.atob(base64);

            return Uint8Array.from(
                [...rawData].map(
                    char => char.charCodeAt(0)
                )
            );
        }

        async function subscribePush() {

            if (
                !("serviceWorker" in navigator) ||
                !("PushManager" in window) ||
                !("Notification" in window)
            ) {
                status.textContent =
                    "هذا المتصفح لا يدعم إشعارات التطبيق.";
                return false;
            }

            status.textContent = "جارٍ تفعيل إشعارات التطبيق...";

            let registration =
                await navigator.serviceWorker.register(
                    "/sw.js",
                    {scope:"/"}
                );

            registration =
                await navigator.serviceWorker.ready;

            const keyResponse =
                await fetch("/push/public-key", {
                    cache: "no-store"
                });

            if (!keyResponse.ok) {
                throw new Error(
                    "تعذر الحصول على مفتاح الإشعارات."
                );
            }

            const keyData =
                await keyResponse.json();

            if (!keyData.public_key) {
                throw new Error(
                    "مفتاح الإشعارات غير موجود."
                );
            }

            const expectedApplicationKey =
                urlBase64ToUint8Array(keyData.public_key);

            let subscription =
                await registration.pushManager.getSubscription();

            // If the server repaired/regenerated its VAPID key, replace the
            // browser subscription so both sides use the same public key.
            if (subscription) {
                const existingKey =
                    subscription.options &&
                    subscription.options.applicationServerKey;

                const existingBytes = existingKey
                    ? new Uint8Array(existingKey)
                    : new Uint8Array();

                const expectedBytes =
                    new Uint8Array(expectedApplicationKey);

                const sameKey =
                    existingBytes.length === expectedBytes.length &&
                    existingBytes.every(
                        (value, index) => value === expectedBytes[index]
                    );

                if (!sameKey) {
                    await subscription.unsubscribe();
                    subscription = null;
                }
            }

            if (!subscription) {
                subscription =
                    await registration.pushManager.subscribe({
                        userVisibleOnly: true,
                        applicationServerKey: expectedApplicationKey
                    });
            }

            const saveResponse =
                await fetch(
                    "/push/subscribe",
                    {
                        method:"POST",
                        headers:{
                            "Content-Type":
                                "application/json"
                        },
                        body:JSON.stringify(
                            subscription
                        )
                    }
                );

            const saveData =
                await saveResponse.json().catch(
                    () => ({})
                );

            if (
                !saveResponse.ok ||
                !saveData.ok
            ) {
                throw new Error(
                    saveData.message ||
                    "تعذر حفظ اشتراك الإشعارات."
                );
            }

            status.textContent =
                "تم تفعيل إشعارات التطبيق بنجاح ✅";

            button.textContent =
                "🔔 الإشعارات مفعّلة";

            button.disabled = true;

            return true;
        }

        async function enablePush() {

            try {

                const permission =
                    await Notification.requestPermission();

                if (permission !== "granted") {

                    status.textContent =
                        "لم يتم تفعيل الإشعارات. يمكنك السماح بها من إعدادات المتصفح.";

                    return;
                }

                await subscribePush();

            } catch (error) {

                console.error(
                    "Push setup error:",
                    error
                );

                const errorName =
                    error && error.name
                        ? error.name
                        : "خطأ";

                const errorMessage =
                    error && error.message
                        ? error.message
                        : "تعذر إنشاء اشتراك الإشعارات.";

                console.error(
                    "Push setup error details:",
                    errorName,
                    errorMessage,
                    error
                );

                status.textContent =
                    "تعذر تفعيل الإشعارات: " +
                    errorMessage;
            }
        }

        button.addEventListener(
            "click",
            enablePush
        );

        if (
            "Notification" in window &&
            Notification.permission === "granted"
        ) {
            subscribePush().catch(
                error => console.error(
                    "Push subscription error:",
                    error
                )
            );
        }

        if (
            "permissions" in navigator &&
            navigator.permissions.query
        ) {
            navigator.permissions.query({
                name:"notifications"
            }).then(
                permissionStatus => {
                    permissionStatus.onchange =
                        function(){
                            if (
                                Notification.permission ===
                                "granted"
                            ) {
                                subscribePush().catch(
                                    error => console.error(
                                        "Push subscription error:",
                                        error
                                    )
                                );
                            }
                        };
                }
            ).catch(
                () => {}
            );
        }

    })();
    </script>
    """

    body = (
        profile
        + push_setup_html
        + "<h3>🔔 تنبيهات الدورات التدريبية</h3>"
        + notifications_html
        + courses_html
        + evaluations_html
        + "<h3>الحضور</h3>"
        + attendance_table
        + "<h3>التعاميم</h3>"
        + messages_html
    )

    return page(
        "بوابة الموظف",
        body
    )


# ============================================================
# التقارير والسجل التدريبي
# ============================================================

def _report_rows(employee_id=None, course_id=None):

    params = []
    where = []

    if employee_id is not None:
        where.append("e.id=?")
        params.append(employee_id)

    if course_id is not None:
        where.append("c.id=?")
        params.append(course_id)

    where_sql = ""
    if where:
        where_sql = "WHERE " + " AND ".join(where)

    participation_condition = "(cr.id IS NOT NULL OR ca.total_days IS NOT NULL OR ev.evaluation_id IS NOT NULL)"
    if where_sql:
        where_sql += " AND " + participation_condition
    else:
        where_sql = "WHERE " + participation_condition

    return q(
        f"""
        SELECT
            e.id AS employee_id,
            e.name AS employee_name,
            e.department,
            e.job,
            e.username,
            c.id AS course_id,
            c.title AS course_title,
            c.trainer,
            c.start_date,
            c.end_date,
            c.place,
            cr.status AS registration_status,
            cr.registered_at,
            COALESCE(ca.present_days, 0) AS present_days,
            COALESCE(ca.absent_days, 0) AS absent_days,
            COALESCE(ca.total_days, 0) AS total_days,
            ev.final_score,
            ev.grade,
            ev.created_at AS evaluation_date
        FROM employees e
        CROSS JOIN courses c
        LEFT JOIN course_registrations cr
            ON cr.employee_id=e.id AND cr.course_id=c.id
        LEFT JOIN (
            SELECT
                employee_id,
                course_id,
                SUM(CASE WHEN manager_status='نعم' THEN 1 ELSE 0 END) AS present_days,
                SUM(CASE WHEN manager_status='لا' THEN 1 ELSE 0 END) AS absent_days,
                COUNT(*) AS total_days
            FROM course_attendance
            GROUP BY employee_id, course_id
        ) ca
            ON ca.employee_id=e.id AND ca.course_id=c.id
        LEFT JOIN (
            SELECT DISTINCT ON (employee_id, course_id)
                id AS evaluation_id,
                employee_id,
                course_id,
                final_score,
                grade,
                created_at
            FROM evaluations
            ORDER BY employee_id, course_id, id DESC
        ) ev
            ON ev.employee_id=e.id AND ev.course_id=c.id
        {where_sql}
        ORDER BY e.name, c.start_date, c.id
        """,
        tuple(params)
    )


def _arabic_pdf_text(value):

    text_value = "" if value is None else str(value)

    if arabic_reshaper and get_display:
        try:
            return get_display(arabic_reshaper.reshape(text_value))
        except Exception:
            return text_value

    return text_value


def _pdf_font_name():

    if SimpleDocTemplate is None:
        return None

    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf",
    ]

    for path in candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("AppDejaVu", path))
                return "AppDejaVu"
            except Exception:
                pass

    return "Helvetica"


@app.route("/reports")
@admin_required
def reports():

    employees = q(
        "SELECT id, name FROM employees WHERE username<>? AND username<>? ORDER BY name",
        ("admin", ADMIN_EMAIL)
    )

    courses = q(
        "SELECT id, title FROM courses ORDER BY id DESC"
    )

    selected_employee = request.args.get("employee_id", "")
    selected_course = request.args.get("course_id", "")

    employee_id = int(selected_employee) if selected_employee.isdigit() else None
    course_id = int(selected_course) if selected_course.isdigit() else None

    rows = _report_rows(employee_id, course_id)

    options_employees = '<option value="">كل الموظفين</option>'
    for employee in employees:
        selected = " selected" if employee_id == employee["id"] else ""
        options_employees += f'<option value="{employee["id"]}"{selected}>{employee["name"]}</option>'

    options_courses = '<option value="">كل الدورات</option>'
    for course in courses:
        selected = " selected" if course_id == course["id"] else ""
        options_courses += f'<option value="{course["id"]}"{selected}>{course["title"]}</option>'

    query_string = ""
    if employee_id is not None:
        query_string += f"employee_id={employee_id}&"
    if course_id is not None:
        query_string += f"course_id={course_id}&"

    html = f"""
    <div class="card">
        <h2>📄 التقارير والسجلات التدريبية</h2>
        <p>يمكنك اختيار موظف أو دورة ثم عرض السجل وتصديره مباشرة بصيغة Excel أو PDF.</p>
        <form method="get">
            <label>الموظف</label>
            <select name="employee_id">{options_employees}</select>
            <label>الدورة</label>
            <select name="course_id">{options_courses}</select>
            <button type="submit">🔎 عرض التقرير</button>
        </form>
    </div>

    <div class="card">
        <a class="btn" href="/reports/export/excel?{query_string}" style="background:#2f6f3e;">📊 تصدير Excel</a>
        <a class="btn" href="/reports/export/pdf?{query_string}" style="background:#8b2f2f;">📄 تصدير PDF</a>
    </div>
    """

    if not rows:
        html += '<div class="empty">لا توجد سجلات تدريبية مطابقة للاختيار الحالي.</div>'
        return page("التقارير والسجلات التدريبية", html)

    table = """
    <table>
        <tr>
            <th>الموظف</th>
            <th>الإدارة</th>
            <th>الدورة</th>
            <th>التسجيل</th>
            <th>الحضور</th>
            <th>الغياب</th>
            <th>التقييم</th>
            <th>التقدير</th>
        </tr>
    """

    for row in rows:
        table += f"""
        <tr>
            <td>{row['employee_name']}</td>
            <td>{row['department'] or ''}</td>
            <td>{row['course_title']}</td>
            <td>{row['registration_status'] or 'سجل تدريبي'}</td>
            <td>{row['present_days'] or 0}</td>
            <td>{row['absent_days'] or 0}</td>
            <td>{row['final_score'] if row['final_score'] is not None else '—'}</td>
            <td>{row['grade'] or '—'}</td>
        </tr>
        """

    table += "</table>"
    return page("التقارير والسجلات التدريبية", html + table)


@app.route("/employee/training-record")
@emp_required
def employee_training_record():

    employee_id = session.get("employee_id")
    employee = q("SELECT * FROM employees WHERE id=?", (employee_id,), one=True)

    if not employee:
        session.clear()
        return redirect(url_for("employee_login"))

    rows = _report_rows(employee_id=employee_id)

    html = f"""
    <div class="card">
        <h2>🎓 سجلي التدريبي</h2>
        <p><strong>الموظف:</strong> {employee['name']}</p>
        <p><strong>الإدارة:</strong> {employee['department'] or ''}</p>
        <p><strong>المسمى الوظيفي:</strong> {employee['job'] or ''}</p>
        <p>يمكنك الاطلاع على سجلك التدريبي من خلال النظام، ولا يتوفر للموظف تنزيل السجل بصيغة Excel أو PDF.</p>
    </div>
    """

    if not rows:
        html += '<div class="empty">لا توجد سجلات تدريبية لك حتى الآن.</div>'
        return page("سجلي التدريبي", html)

    table = """
    <table>
        <tr>
            <th>الدورة</th>
            <th>المدرب</th>
            <th>التاريخ</th>
            <th>الحضور</th>
            <th>الغياب</th>
            <th>التقييم</th>
            <th>التقدير</th>
        </tr>
    """

    for row in rows:
        table += f"""
        <tr>
            <td>{row['course_title']}</td>
            <td>{row['trainer'] or ''}</td>
            <td>{row['start_date'] or ''} إلى {row['end_date'] or ''}</td>
            <td>{row['present_days'] or 0}</td>
            <td>{row['absent_days'] or 0}</td>
            <td>{row['final_score'] if row['final_score'] is not None else '—'}</td>
            <td>{row['grade'] or '—'}</td>
        </tr>
        """

    table += "</table>"
    return page("سجلي التدريبي", html + table)


@app.route("/reports/export/excel")
@admin_required
def export_training_excel():

    if Workbook is None:
        return "مكتبة openpyxl غير مثبتة. أضف openpyxl إلى requirements.txt", 500

    employee_id = request.args.get("employee_id")
    course_id = request.args.get("course_id")
    employee_id = int(employee_id) if employee_id and employee_id.isdigit() else None
    course_id = int(course_id) if course_id and course_id.isdigit() else None

    rows = _report_rows(employee_id, course_id)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "السجل التدريبي"

    headers = [
        "اسم الموظف", "الإدارة", "المسمى الوظيفي", "الدورة", "المدرب",
        "بداية الدورة", "نهاية الدورة", "مكان التدريب", "حالة التسجيل",
        "الحضور", "الغياب", "إجمالي الأيام", "التقييم النهائي", "التقدير", "تاريخ التقييم"
    ]

    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in rows:
        sheet.append([
            row["employee_name"], row["department"] or "", row["job"] or "",
            row["course_title"], row["trainer"] or "", row["start_date"] or "",
            row["end_date"] or "", row["place"] or "", row["registration_status"] or "",
            row["present_days"] or 0, row["absent_days"] or 0, row["total_days"] or 0,
            row["final_score"] if row["final_score"] is not None else "",
            row["grade"] or "", row["evaluation_date"] or ""
        ])

    for column_cells in sheet.columns:
        max_length = max(len(str(cell.value or "")) for cell in column_cells)
        sheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 2, 12), 35)

    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name="training-record.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


@app.route("/reports/export/pdf")
@admin_required
def export_training_pdf():

    if SimpleDocTemplate is None:
        return "مكتبة reportlab غير مثبتة. أضف reportlab إلى requirements.txt", 500

    employee_id = request.args.get("employee_id")
    course_id = request.args.get("course_id")
    employee_id = int(employee_id) if employee_id and employee_id.isdigit() else None
    course_id = int(course_id) if course_id and course_id.isdigit() else None

    rows = _report_rows(employee_id, course_id)

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        rightMargin=25,
        leftMargin=25,
        topMargin=25,
        bottomMargin=25
    )

    font_name = _pdf_font_name()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ArabicTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=16,
        alignment=TA_CENTER,
        leading=20
    )
    cell_style = ParagraphStyle(
        "ArabicCell",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=8,
        alignment=TA_RIGHT,
        leading=10
    )

    story = [
        Paragraph(_arabic_pdf_text("نظام إدارة التدريب والتأهيل"), title_style),
        Spacer(1, 12),
        Paragraph(_arabic_pdf_text("السجل التدريبي والتقرير"), title_style),
        Spacer(1, 12)
    ]

    data = [[
        Paragraph(_arabic_pdf_text("الموظف"), cell_style),
        Paragraph(_arabic_pdf_text("الإدارة"), cell_style),
        Paragraph(_arabic_pdf_text("الدورة"), cell_style),
        Paragraph(_arabic_pdf_text("التسجيل"), cell_style),
        Paragraph(_arabic_pdf_text("الحضور"), cell_style),
        Paragraph(_arabic_pdf_text("الغياب"), cell_style),
        Paragraph(_arabic_pdf_text("التقييم"), cell_style),
        Paragraph(_arabic_pdf_text("التقدير"), cell_style)
    ]]

    for row in rows:
        data.append([
            Paragraph(_arabic_pdf_text(row["employee_name"]), cell_style),
            Paragraph(_arabic_pdf_text(row["department"] or ""), cell_style),
            Paragraph(_arabic_pdf_text(row["course_title"]), cell_style),
            Paragraph(_arabic_pdf_text(row["registration_status"] or ""), cell_style),
            Paragraph(_arabic_pdf_text(row["present_days"] or 0), cell_style),
            Paragraph(_arabic_pdf_text(row["absent_days"] or 0), cell_style),
            Paragraph(_arabic_pdf_text(row["final_score"] if row["final_score"] is not None else "—"), cell_style),
            Paragraph(_arabic_pdf_text(row["grade"] or "—"), cell_style)
        ])

    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "RIGHT")
    ]))

    story.append(table)
    document.build(story)
    output.seek(0)

    return send_file(
        output,
        as_attachment=True,
        download_name="training-record.pdf",
        mimetype="application/pdf"
    )


# ============================================================
# فحص بسيط للتطبيق
# ============================================================

@app.route("/health")
def health():

    try:

        ensure_database()

        return jsonify(
            {
                "status": "ok",
                "database": "connected",
                "application": "training-ministry-system"
            }
        )

    except Exception as error:

        return jsonify(
            {
                "status": "error",
                "message": str(error)
            }
        ), 500


# ============================================================
# تشغيل التطبيق
# ============================================================

if __name__ == "__main__":

    port = int(
        os.environ.get(
            "PORT",
            "5000"
        )
    )

    app.run(
        host="0.0.0.0",
        port=port
    )