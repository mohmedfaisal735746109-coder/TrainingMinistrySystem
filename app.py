import os
import json
from datetime import datetime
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
    send_from_directory
)

from werkzeug.security import generate_password_hash, check_password_hash


# ============================================================
# PostgreSQL
# ============================================================

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except Exception:
    psycopg2 = None
    RealDictCursor = None


# ============================================================
# Web Push
# ============================================================

try:
    from pywebpush import webpush
except Exception:
    webpush = None


# ============================================================
# إعداد التطبيق
# ============================================================

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    "change-this-secret-key"
)

DB_URL = os.environ.get("DATABASE_URL")


# ============================================================
# إعدادات إشعارات الهاتف
# ============================================================

VAPID_PUBLIC_KEY = os.environ.get(
    "VAPID_PUBLIC_KEY",
    ""
)

VAPID_PRIVATE_KEY = os.environ.get(
    "VAPID_PRIVATE_KEY",
    ""
)

VAPID_CLAIMS_EMAIL = os.environ.get(
    "VAPID_CLAIMS_EMAIL",
    "mailto:mohmedfaisal735746109-coder@gmail.com"
)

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
                password_hash TEXT
            )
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
            CREATE TABLE IF NOT EXISTS course_ratings(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                course_id INTEGER NOT NULL,
                rating INTEGER NOT NULL,
                comments TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(employee_id, course_id)
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS employee_messages(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                reply TEXT,
                created_at TEXT NOT NULL,
                replied_at TEXT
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

        # تقييمات مدير النظام لأداء الموظفين
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS employee_performance_reviews(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                evaluator_name TEXT NOT NULL,
                performance INTEGER NOT NULL,
                commitment INTEGER NOT NULL,
                teamwork INTEGER NOT NULL,
                quality INTEGER NOT NULL,
                discipline INTEGER NOT NULL,
                strengths TEXT,
                improvement_areas TEXT,
                notes TEXT,
                total_score NUMERIC(5,2) NOT NULL,
                status TEXT NOT NULL DEFAULT 'معتمد',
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

        # جدول اشتراكات إشعارات الهاتف للموظفين
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS push_subscriptions(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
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
                UNIQUE(employee_id, course_id)
            )
            """
        )

        # حالة طلب التسجيل: معلق / مقبول / مرفوض
        cursor.execute(
            "ALTER TABLE course_registrations ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'pending'"
        )
        cursor.execute(
            "ALTER TABLE course_registrations ADD COLUMN IF NOT EXISTS decision_note TEXT"
        )
        cursor.execute(
            "ALTER TABLE course_registrations ADD COLUMN IF NOT EXISTS decided_at TEXT"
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
        font-size:19px !important;
    }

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
                رسائل الموظفين
            </a>

            <a href="/training-needs/admin">
                استبانة الاحتياج التدريبي
            </a>

            <a href="/evaluations">
                التقييمات
            </a>

            <a href="/logout">
                خروج
            </a>

        {% elif session.get('role') == 'employee' %}

            <a href="/employee">
                بوابتي
            </a>

            <a href="/training-needs">
                استبانة الاحتياج التدريبي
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

    <script>
    (async function () {

        try {

            if (
                !("serviceWorker" in navigator)
                || !("Notification" in window)
                || {{ "false" if session.get("role") != "employee" else "true" }}
            ) {
                return;
            }

            const registration =
                await navigator.serviceWorker.register(
                    "/sw.js"
                );

            const keyResponse =
                await fetch(
                    "/api/push/public-key"
                );

            const keyData =
                await keyResponse.json();

            if (
                !keyData.publicKey
                || Notification.permission === "denied"
            ) {
                return;
            }

            let permission =
                Notification.permission;

            if (permission === "default") {

                permission =
                    await Notification.requestPermission();
            }

            if (permission !== "granted") {
                return;
            }

            const rawKey =
                keyData.publicKey
                    .replace(/-/g, "+")
                    .replace(/_/g, "/");

            const padding =
                "=".repeat(
                    (4 - rawKey.length % 4) % 4
                );

            const applicationServerKey =
                Uint8Array.from(
                    atob(rawKey + padding),
                    function (char) {
                        return char.charCodeAt(0);
                    }
                );

            let subscription =
                await registration.pushManager.getSubscription();

            if (!subscription) {

                subscription =
                    await registration.pushManager.subscribe(
                        {
                            userVisibleOnly: true,
                            applicationServerKey:
                                applicationServerKey
                        }
                    );
            }

            await fetch(
                "/api/push/subscribe",
                {
                    method: "POST",
                    headers: {
                        "Content-Type":
                            "application/json"
                    },
                    body:
                        JSON.stringify(subscription)
                }
            );

        } catch (error) {

            console.log(
                "Push notification setup:",
                error
            );
        }

    })();
    </script>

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
# Web Push
# ============================================================

def send_push_to_employee(employee_id, title, body, url="/employee"):

    if (
        webpush is None
        or not VAPID_PUBLIC_KEY
        or not VAPID_PRIVATE_KEY
    ):
        return

    rows = q(
        """
        SELECT id, endpoint, p256dh, auth
        FROM push_subscriptions
        WHERE employee_id=?
        """,
        (employee_id,)
    )
    payload = json.dumps(
        {"title": title, "body": body, "url": url},
        ensure_ascii=False
    )
    for row in rows:
        try:
            webpush(
                subscription_info={
                    "endpoint": row["endpoint"],
                    "keys": {"p256dh": row["p256dh"], "auth": row["auth"]}
                },
                data=payload,
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims={"sub": VAPID_CLAIMS_EMAIL}
            )
        except Exception:
            pass


def send_push_to_all(title, body, url="/employee"):

    if (
        webpush is None
        or not VAPID_PUBLIC_KEY
        or not VAPID_PRIVATE_KEY
    ):
        return

    rows = q(
        """
        SELECT
            id,
            endpoint,
            p256dh,
            auth
        FROM push_subscriptions
        """
    )

    payload = json.dumps(
        {
            "title": title,
            "body": body,
            "url": url
        },
        ensure_ascii=False
    )

    for row in rows:

        subscription = {
            "endpoint": row["endpoint"],
            "keys": {
                "p256dh": row["p256dh"],
                "auth": row["auth"]
            }
        }

        try:

            webpush(
                subscription_info=subscription,
                data=payload,
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims={
                    "sub": VAPID_CLAIMS_EMAIL
                }
            )

        except Exception as error:

            error_text = str(error)

            if (
                "404" in error_text
                or "410" in error_text
            ):

                try:

                    q(
                        """
                        DELETE FROM push_subscriptions
                        WHERE id=?
                        """,
                        (row["id"],),
                        commit=True
                    )

                except Exception:
                    pass


@app.route("/api/push/public-key")
def push_public_key():

    return jsonify(
        {
            "publicKey": VAPID_PUBLIC_KEY
        }
    )


@app.route(
    "/api/push/subscribe",
    methods=["POST"]
)
@emp_required
def push_subscribe():

    data = request.get_json(
        silent=True
    ) or {}

    endpoint = str(
        data.get("endpoint", "")
    ).strip()

    keys = data.get("keys") or {}

    p256dh = str(
        keys.get("p256dh", "")
    ).strip()

    auth = str(
        keys.get("auth", "")
    ).strip()

    if not endpoint or not p256dh or not auth:

        return jsonify(
            {
                "ok": False,
                "message": "بيانات الاشتراك غير مكتملة"
            }
        ), 400

    q(
        """
        INSERT INTO push_subscriptions(
            employee_id,
            endpoint,
            p256dh,
            auth,
            created_at
        )
        VALUES(
            ?,
            ?,
            ?,
            ?,
            ?
        )
        ON CONFLICT(endpoint)
        DO UPDATE SET
            employee_id=EXCLUDED.employee_id,
            p256dh=EXCLUDED.p256dh,
            auth=EXCLUDED.auth,
            created_at=EXCLUDED.created_at
        """,
        (
            session.get("employee_id"),
            endpoint,
            p256dh,
            auth,
            datetime.now().strftime(
                "%Y-%m-%d %H:%M"
            )
        ),
        commit=True
    )

    return jsonify(
        {
            "ok": True
        }
    )


@app.route(
    "/api/push/unsubscribe",
    methods=["POST"]
)
@emp_required
def push_unsubscribe():

    data = request.get_json(
        silent=True
    ) or {}

    endpoint = str(
        data.get("endpoint", "")
    ).strip()

    if endpoint:

        q(
            """
            DELETE FROM push_subscriptions
            WHERE employee_id=?
            AND endpoint=?
            """,
            (
                session.get("employee_id"),
                endpoint
            ),
            commit=True
        )

    return jsonify(
        {
            "ok": True
        }
    )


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

    return send_from_directory(
        BASE_DIR,
        "sw.js"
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


        <!-- التقييمات -->
        <div class="card">
            <div class="big">⭐</div>
            <h3>التقييمات</h3>
            <p>متابعة سجلات مشاركة الموظفين في البرامج التدريبية.</p>
            <a class="btn" href="/evaluations">فتح التقييمات</a>
        </div>

        <div class="card">
            <div class="big">👤</div>
            <h3>تقييم أداء الموظفين</h3>
            <p>تقييم أداء الموظف ومتابعة نقاط القوة ومجالات التحسين.</p>
            <a class="btn" href="/employee-performance">فتح تقييم الموظفين</a>
        </div>

        <div class="card">
            <div class="big">✉️</div>
            <h3>رسائل الموظفين</h3>
            <p>استقبال رسائل الموظفين والرد عليها.</p>
            <a class="btn" href="/employee-messages">فتح رسائل الموظفين</a>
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

            <a href="/training-needs/admin">
                استبانة الاحتياج التدريبي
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
            DELETE FROM push_subscriptions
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

            send_push_to_all(
                "📢 دورة تدريبية جديدة",
                notification_body,
                "/employee#available-courses"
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
            ) AS registered_count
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
# موافقة / رفض طلب تسجيل موظف في دورة
# ============================================================

@app.route("/courses/registration/<int:registration_id>/decision", methods=["POST"])
@admin_required
def decide_course_registration(registration_id):
    decision = request.form.get("decision", "").strip()
    note = request.form.get("note", "").strip()
    if decision not in ("approved", "rejected"):
        flash("قرار غير صحيح.")
        return redirect(request.referrer or url_for("courses"))

    row = q("""
        SELECT cr.id, cr.employee_id, c.title
        FROM course_registrations cr
        JOIN courses c ON c.id=cr.course_id
        WHERE cr.id=?
    """, (registration_id,), one=True)
    if not row:
        flash("طلب التسجيل غير موجود.")
        return redirect(url_for("courses"))

    status_ar = "مقبول" if decision == "approved" else "مرفوض"
    q("""
        UPDATE course_registrations
        SET status=?, decision_note=?, decided_at=?
        WHERE id=?
    """, (decision, note, datetime.now().strftime("%Y-%m-%d %H:%M"), registration_id), commit=True)

    try:
        send_push_to_employee(
            row["employee_id"],
            "تحديث طلب التسجيل في الدورة",
            f"طلبك لدورة «{row['title']}» أصبح {status_ar}." + (f" السبب: {note}" if note and decision == "rejected" else ""),
            "/employee"
        )
    except Exception:
        pass

    flash(f"تم {status_ar} طلب التسجيل بنجاح.")
    return redirect(request.referrer or url_for("courses"))


# ============================================================
# عرض الموظفين المسجلين في الدورة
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
            cr.decision_note,
            cr.id AS registration_id,
            e.name,
            e.department,
            e.job,
            e.phone,
            e.username
        FROM course_registrations cr
        JOIN employees e
            ON e.id=cr.employee_id
        WHERE cr.course_id=?
        ORDER BY cr.id DESC
        """,
        (course_id,)
    )

    table = """
    <div class="card">

        <h3>
            👥 الموظفون المسجلون في الدورة
        </h3>

        <p>
            الدورة: <strong>COURSE_TITLE</strong>
        </p>

        <p>
            عدد المسجلين: <strong>REGISTERED_COUNT</strong>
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
            <th>تاريخ التسجيل</th>
            <th>حالة الطلب</th>
            <th>الإجراء</th>
        </tr>
    """

    if rows:

        for index, row in enumerate(rows, 1):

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

                <td>{row["registered_at"]}</td>
                <td>
                    {"معلق" if row["status"] == "pending" else "مقبول" if row["status"] == "approved" else "مرفوض"}
                    {("<br><small>" + (row["decision_note"] or "") + "</small>") if row["decision_note"] else ""}
                </td>
                <td>
                    {('<form method="post" action="/courses/registration/' + str(row["registration_id"]) + '/decision" style="display:inline"><button name="decision" value="approved">موافقة</button></form>') if row["status"] == "pending" else ""}
                    {('<form method="post" action="/courses/registration/' + str(row["registration_id"]) + '/decision" style="display:inline"><input name="note" placeholder="سبب الرفض"><button name="decision" value="rejected" style="background:#b42318">رفض</button></form>') if row["status"] == "pending" else ""}
                </td>
            </tr>
            """

    else:

        table += """
        <tr>

            <td colspan="7">
                لا يوجد موظفون مسجلون في هذه الدورة حتى الآن.
            </td>

        </tr>
        """

    table += "</table>"

    course_title = course["title"] or ""

    table = table.replace(
        "COURSE_TITLE",
        course_title
    ).replace(
        "REGISTERED_COUNT",
        str(len(rows))
    )

    return page(
        "الموظفون المسجلون في الدورة",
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
# تسجيل الموظف في الدورة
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
        SELECT id
        FROM course_registrations
        WHERE employee_id=?
        AND course_id=?
        """,
        (employee_id, course_id),
        one=True
    )

    if existing:

        flash(
            "أنت مسجل بالفعل في هذه الدورة."
        )

        return redirect(
            url_for("employee_portal")
        )

    seats = course["seats"] or 0

    if seats > 0:

        count_row = q(
            """
            SELECT COUNT(*) AS total
            FROM course_registrations
            WHERE course_id=?
            """,
            (course_id,),
            one=True
        )

        registered_count = int(
            count_row["total"] or 0
        )

        if registered_count >= seats:

            flash(
                "عذراً، اكتمل عدد المقاعد المتاحة لهذه الدورة."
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
                registered_at
            )
            VALUES(
                ?,
                ?,
                ?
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
            f"تم إرسال طلب التسجيل في دورة «{course['title']}» إلى مدير النظام للموافقة."
        )

    except Exception:

        flash(
            "تعذر تسجيلك في الدورة. ربما تم التسجيل فيها مسبقاً."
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

    return page(
        "الحضور والغياب",
        form + table
    )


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
                    datetime.now().strftime(
                        "%Y-%m-%d %H:%M"
                    )
                ),
                commit=True
            )

            send_push_to_all(
                "📢 " + title,
                body,
                "/employee"
            )

            flash(
                "تم نشر التعميم"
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

    inbox_rows = q("""
        SELECT m.*, e.name AS employee_name
        FROM employee_messages m
        LEFT JOIN employees e ON e.id = m.employee_id
        ORDER BY m.id DESC
    """)
    inbox = "<h3>رسائل الموظفين</h3>"
    for item in inbox_rows:
        inbox += f"""
        <div class="card">
          <strong>{item['employee_name'] or 'موظف'}</strong>
          <h3>{item['subject']}</h3>
          <p>{item['body']}</p>
          <small>{item['created_at']}</small>
          <form method="post" action="/employee-messages/reply/{item['id']}">
            <textarea name="reply" rows="3" placeholder="اكتب الرد" required>{item['reply'] or ''}</textarea>
            <button type="submit">إرسال الرد</button>
          </form>
          {('<p><strong>الرد السابق:</strong> '+item['reply']+'</p>') if item['reply'] else ''}
        </div>
        """
    if not inbox_rows:
        inbox += '<div class="empty">لا توجد رسائل من الموظفين حالياً.</div>'

    return page(
        "التعاميم ورسائل الموظفين",
        form + items + inbox
    )


@app.route("/employee-messages")
@admin_required
def employee_messages():
    rows = q("""
        SELECT m.*, e.name AS employee_name
        FROM employee_messages m
        LEFT JOIN employees e ON e.id = m.employee_id
        ORDER BY m.id DESC
    """)
    body = ""
    for item in rows:
        body += f"""
        <div class="card">
          <strong>{item['employee_name'] or 'موظف'}</strong>
          <h3>{item['subject']}</h3>
          <p>{item['body']}</p>
          <small>{item['created_at']}</small>
          <form method="post" action="/employee-messages/reply/{item['id']}">
            <textarea name="reply" rows="3" placeholder="اكتب الرد" required>{item['reply'] or ''}</textarea>
            <button type="submit">إرسال الرد</button>
          </form>
          {('<p><strong>الرد:</strong> '+item['reply']+'</p>') if item['reply'] else ''}
        </div>
        """
    if not rows:
        body = '<div class="empty">لا توجد رسائل من الموظفين حالياً.</div>'
    return page("رسائل الموظفين", body)


@app.route("/employee-messages/reply/<int:message_id>", methods=["POST"])
@admin_required
def reply_employee_message(message_id):
    reply = request.form.get("reply", "").strip()
    if not reply:
        flash("يرجى كتابة الرد")
    else:
        q("UPDATE employee_messages SET reply=?, replied_at=? WHERE id=?",
          (reply, datetime.now().strftime("%Y-%m-%d %H:%M"), message_id), commit=True)
        flash("تم حفظ الرد")
    return redirect(url_for("employee_messages"))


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
# تقييم مدير النظام لأداء الموظفين
# ============================================================

@app.route("/employee-performance", methods=["GET", "POST"])
@admin_required
def employee_performance():
    if request.method == "POST":
        employee_id = request.form.get("employee_id", type=int)
        scores = {
            "performance": request.form.get("performance", type=int),
            "commitment": request.form.get("commitment", type=int),
            "teamwork": request.form.get("teamwork", type=int),
            "quality": request.form.get("quality", type=int),
            "discipline": request.form.get("discipline", type=int),
        }
        strengths = request.form.get("strengths", "").strip()
        improvement_areas = request.form.get("improvement_areas", "").strip()
        notes = request.form.get("notes", "").strip()

        employee = q("SELECT id, name FROM employees WHERE id=?",
                     (employee_id,), one=True) if employee_id else None
        if not employee or any(v not in (1, 2, 3, 4, 5) for v in scores.values()):
            flash("يرجى اختيار موظف وإدخال جميع الدرجات من 1 إلى 5.")
            return redirect(url_for("employee_performance"))

        total_score = round(sum(scores.values()) / 5, 2)
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        q("""
            INSERT INTO employee_performance_reviews(
                employee_id, evaluator_name, performance, commitment,
                teamwork, quality, discipline, strengths, improvement_areas,
                notes, total_score, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'معتمد', ?)
        """, (employee_id, MANAGER_NAME, scores["performance"],
              scores["commitment"], scores["teamwork"], scores["quality"],
              scores["discipline"], strengths, improvement_areas, notes,
              total_score, created_at), commit=True)

        flash("تم حفظ تقييم أداء الموظف واعتماده.")
        try:
            send_push_to_employee(
                employee_id,
                "تم اعتماد تقييمك الوظيفي",
                "تمت إضافة تقييم أداء إلى سجلك الوظيفي. يرجى الدخول إلى بوابة الموظف.",
                "/employee"
            )
        except Exception:
            pass
        return redirect(url_for("employee_performance"))

    employees_rows = q("""
        SELECT id, name, department, job
        FROM employees
        WHERE username IS DISTINCT FROM ?
        ORDER BY name
    """, (ADMIN_EMAIL,))
    reviews = q("""
        SELECT r.*, e.name AS employee_name
        FROM employee_performance_reviews r
        JOIN employees e ON e.id=r.employee_id
        ORDER BY r.id DESC
    """)
    body = """
    <div class="card">
      <h2>تقييم أداء الموظفين</h2>
      <p>يُقيّم مدير النظام كل معيار من 1 إلى 5، ويُعتمد التقييم ليظهر للموظف في بوابته.</p>
      <form method="post">
        <label>الموظف</label>
        <select name="employee_id" required>
          <option value="">اختر الموظف</option>
          {% for e in employees_rows %}
          <option value="{{ e.id }}">{{ e.name }} — {{ e.department or '' }} — {{ e.job or '' }}</option>
          {% endfor %}
        </select>
        <label>مستوى إنجاز المهام (1 إلى 5)</label>
        <select name="performance" required><option value="">اختر الدرجة</option>{% for n in range(1,6) %}<option value="{{ n }}">{{ n }}</option>{% endfor %}</select>
        <label>الالتزام بالعمل (1 إلى 5)</label>
        <select name="commitment" required><option value="">اختر الدرجة</option>{% for n in range(1,6) %}<option value="{{ n }}">{{ n }}</option>{% endfor %}</select>
        <label>التعاون والعمل الجماعي (1 إلى 5)</label>
        <select name="teamwork" required><option value="">اختر الدرجة</option>{% for n in range(1,6) %}<option value="{{ n }}">{{ n }}</option>{% endfor %}</select>
        <label>جودة العمل والدقة (1 إلى 5)</label>
        <select name="quality" required><option value="">اختر الدرجة</option>{% for n in range(1,6) %}<option value="{{ n }}">{{ n }}</option>{% endfor %}</select>
        <label>الانضباط وتحمل المسؤولية (1 إلى 5)</label>
        <select name="discipline" required><option value="">اختر الدرجة</option>{% for n in range(1,6) %}<option value="{{ n }}">{{ n }}</option>{% endfor %}</select>
        <label>نقاط القوة</label><textarea name="strengths" rows="3"></textarea>
        <label>مجالات التحسين</label><textarea name="improvement_areas" rows="3"></textarea>
        <label>ملاحظات مدير النظام</label><textarea name="notes" rows="3"></textarea>
        <button type="submit">حفظ واعتماد التقييم</button>
      </form>
    </div>
    <h3>التقييمات السابقة</h3>
    <table><tr><th>الموظف</th><th>الدرجة</th><th>التاريخ</th><th>الحالة</th></tr>
    {% for r in reviews %}
    <tr><td>{{ r.employee_name }}</td><td>{{ r.total_score }} / 5</td><td>{{ r.created_at }}</td><td>{{ r.status }}</td></tr>
    {% else %}<tr><td colspan="4">لا توجد تقييمات حتى الآن.</td></tr>{% endfor %}
    </table>
    """
    return render_template_string(
        page("تقييم أداء الموظفين", body),
        employees_rows=employees_rows,
        reviews=reviews
    )


# ============================================================
# إدارة استبانة الاحتياج التدريبي للمدير
# ============================================================

# صفحة متابعة تقييم البرامج التدريبية
@app.route("/evaluations")
@app.route("/admin/evaluations")
@admin_required
def evaluations_alias():
    rows = q("""
        SELECT a.*, e.name AS employee_name, c.title AS course_title
        FROM attendance a
        LEFT JOIN employees e ON e.id = a.employee_id
        LEFT JOIN courses c ON c.id = a.course_id
        ORDER BY a.id DESC
    """)
    table = """
    <div class="card">
      <h2>متابعة تقييم البرامج التدريبية</h2>
      <p>سجلات مشاركة الموظفين في البرامج التدريبية لمتابعة النتائج.</p>
      <a class="btn" href="/admin-dashboard">العودة إلى لوحة الإدارة</a>
    </div>
    <table><tr><th>الموظف</th><th>البرنامج التدريبي</th><th>الحالة</th><th>التاريخ</th></tr>
    """
    for row in rows:
        table += f"<tr><td>{row['employee_name'] or ''}</td><td>{row['course_title'] or ''}</td><td>{row['status'] or ''}</td><td>{row['date'] or ''}</td></tr>"
    if not rows:
        table += '<tr><td colspan="4">لا توجد سجلات حالياً.</td></tr>'
    table += "</table>"
    return page("التقييمات", table)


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
# بوابة الموظف
# ============================================================

@app.route("/course-rating", methods=["POST"])
@emp_required
def submit_course_rating():
    employee_id = session.get("employee_id")
    course_id = request.form.get("course_id", type=int)
    rating = request.form.get("rating", type=int)
    comments = request.form.get("comments", "").strip()
    attended = q("""
        SELECT id FROM attendance
        WHERE employee_id=? AND course_id=?
        LIMIT 1
    """, (employee_id, course_id), one=True)
    if not attended or rating not in (1, 2, 3, 4, 5):
        flash("التقييم متاح للدورات التي حضرتها فقط، اختر تقييماً من 1 إلى 5")
    else:
        q("""
            INSERT INTO course_ratings(employee_id, course_id, rating, comments, created_at)
            VALUES(?, ?, ?, ?, ?)
            ON CONFLICT(employee_id, course_id)
            DO UPDATE SET rating=EXCLUDED.rating, comments=EXCLUDED.comments, created_at=EXCLUDED.created_at
        """, (employee_id, course_id, rating, comments, datetime.now().strftime("%Y-%m-%d %H:%M")), commit=True)
        flash("تم إرسال تقييم الدورة بنجاح")
    return redirect(url_for("employee_portal"))


@app.route("/employee-message", methods=["POST"])
@emp_required
def submit_employee_message():
    employee_id = session.get("employee_id")
    subject = request.form.get("subject", "").strip()
    body = request.form.get("body", "").strip()
    if not subject or not body:
        flash("يرجى كتابة موضوع الرسالة ونصها")
    else:
        q("""
            INSERT INTO employee_messages(employee_id, subject, body, created_at)
            VALUES(?, ?, ?, ?)
        """, (employee_id, subject, body, datetime.now().strftime("%Y-%m-%d %H:%M")), commit=True)
        flash("تم إرسال رسالتك إلى الإدارة")
    return redirect(url_for("employee_portal"))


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
            ) AS registered_count,
            EXISTS(
                SELECT 1
                FROM course_registrations cr_exists
                WHERE cr_exists.course_id=c.id
                AND cr_exists.employee_id=?
            ) AS is_registered,
            (
                SELECT cr_status.status
                FROM course_registrations cr_status
                WHERE cr_status.course_id=c.id
                AND cr_status.employee_id=?
            ) AS registration_status
        FROM courses c
        ORDER BY c.id DESC
        """,
        (employee_id, employee_id)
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
    <h3>📚 الدورات التدريبية المتاحة والتسجيل</h3>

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

            is_registered = bool(
                course["is_registered"]
            )
            registration_status = course["registration_status"]

            if is_registered and registration_status == "pending":
                action_html = """
                <div class="alert" style="background:#fff8e1;border-right:6px solid #d99a00;">
                    ⏳ طلبك قيد المراجعة لدى مدير النظام.
                </div>
                """
            elif is_registered and registration_status == "approved":
                action_html = """
                <div class="alert" style="background:#e9f7ef;border-right:6px solid #2f6f3e;">
                    ✅ تمت الموافقة على تسجيلك في هذه الدورة.
                </div>
                """
            elif is_registered and registration_status == "rejected":
                action_html = """
                <div class="alert" style="background:#fff1f0;border-right:6px solid #b42318;">
                    ❌ تم رفض طلب التسجيل. يمكنك التواصل مع مدير النظام.
                </div>
                """

            elif seats > 0 and registered_count >= seats:

                action_html = """
                <div
                    class="alert"
                    style="background:#fff1f0;border-right:6px solid #b42318;"
                >
                    ❌ اكتمل عدد المقاعد المتاحة.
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
                        📝 التسجيل في الدورة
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

    </div>
    """

    # تقييمات مدير النظام المعتمدة التي تخص هذا الموظف
    performance_review_rows = q("""
        SELECT * FROM employee_performance_reviews
        WHERE employee_id=? AND status='معتمد'
        ORDER BY id DESC
    """, (employee_id,))
    performance_review_html = '<section id="manager-reviews"><h3>📝 تقييم أداء الموظف من مدير النظام</h3>'
    if performance_review_rows:
        for review in performance_review_rows:
            performance_review_html += f"""
            <div class="card">
              <strong>الدرجة النهائية: {review["total_score"]} من 5</strong>
              <p>إنجاز المهام: {review["performance"]} | الالتزام: {review["commitment"]}</p>
              <p>التعاون: {review["teamwork"]} | جودة العمل: {review["quality"]} | الانضباط: {review["discipline"]}</p>
              <p><strong>نقاط القوة:</strong> {review["strengths"] or "—"}</p>
              <p><strong>مجالات التحسين:</strong> {review["improvement_areas"] or "—"}</p>
              <p><strong>ملاحظات المدير:</strong> {review["notes"] or "—"}</p>
              <small>{review["created_at"]}</small>
            </div>
            """
    else:
        performance_review_html += '<div class="empty">لا يوجد تقييم أداء معتمد حتى الآن.</div>'
    performance_review_html += '</section>'

    # تقييمات الموظف للدورات التي حضرها، بما فيها تقييمات ما قبل وبعد الدورة
    evaluation_rows = q("""
        SELECT v.*, c.title AS course_title
        FROM evaluations v
        JOIN courses c ON c.id=v.course_id
        WHERE v.employee_id=?
        ORDER BY v.id DESC
    """, (employee_id,))
    ratings_html = '<section id="ratings"><h3>⭐ تقييماتي قبل وبعد الدورات</h3>'
    if evaluation_rows:
        for ev in evaluation_rows:
            ratings_html += f"""
            <div class="card">
              <strong>{ev["course_title"]}</strong>
              <p>التقييم: {ev["grade"] or ev["rating"] or "—"} | النتيجة: {ev["final_score"] or "—"}</p>
              <p>نقاط القوة: {ev["strengths"] or "—"}</p>
              <p>ملاحظات: {ev["notes"] or "—"}</p>
              <small>{ev["created_at"] or ""}</small>
            </div>
            """
    else:
        ratings_html += '<div class="empty">لا توجد تقييمات مسجلة لك حتى الآن.</div>'
    ratings_html += '</section>'

    # رسائل الموظف وردود الإدارة
    my_messages = q("""
        SELECT * FROM employee_messages
        WHERE employee_id=? ORDER BY id DESC
    """, (employee_id,))
    message_box = """
    <section id="messages">
      <h3>✉️ مراسلة مدير النظام</h3>
      <div class="card">
        <form method="post" action="/employee-message">
          <input name="subject" placeholder="موضوع الرسالة" required>
          <textarea name="body" rows="4" placeholder="اكتب رسالتك إلى مدير النظام" required></textarea>
          <button type="submit">إرسال الرسالة</button>
        </form>
      </div>
      <h3>رسائلي وردود الإدارة</h3>
    """
    for msg in my_messages:
        message_box += f"""
        <div class="card">
          <strong>{msg["subject"]}</strong>
          <p>{msg["body"]}</p>
          <small>{msg["created_at"]}</small>
          <p><strong>رد الإدارة:</strong> {msg["reply"] or "بانتظار الرد"}</p>
        </div>
        """
    message_box += '</section>'

    training_record_rows = q("""
        SELECT c.title AS course, cr.registered_at,
               a.status AS attendance_status, a.date AS attendance_date
        FROM course_registrations cr
        JOIN courses c ON c.id=cr.course_id
        LEFT JOIN attendance a ON a.course_id=cr.course_id AND a.employee_id=cr.employee_id
        WHERE cr.employee_id=?
        ORDER BY cr.id DESC
    """, (employee_id,))
    training_record_html = '<section id="training-record"><h3>📁 سجلي التدريبي</h3><table><tr><th>الدورة</th><th>تاريخ التسجيل</th><th>الحضور</th><th>تاريخ الحضور</th></tr>'
    for item in training_record_rows:
        training_record_html += f'<tr><td>{item["course"]}</td><td>{item["registered_at"] or "—"}</td><td>{item["attendance_status"] or "—"}</td><td>{item["attendance_date"] or "—"}</td></tr>'
    if not training_record_rows:
        training_record_html += '<tr><td colspan="4">لا توجد دورات مسجلة حتى الآن.</td></tr>'
    training_record_html += '</table></section>'

    profile = profile.replace(
        '</div>',
        """
        <nav class="card" style="display:flex;flex-wrap:wrap;gap:10px;">
          <a class="btn" href="/training-needs">استبانة الاحتياج التدريبي</a>
          <a class="btn" href="#courses">الدورات المتوفرة</a>
          <a class="btn" href="#ratings">تقييماتي قبل وبعد الدورات</a>
          <a class="btn" href="#attendance">حافظة حضور الدورة</a>
          <a class="btn" href="#training-record">سجلي التدريبي</a>
          <a class="btn" href="#messages">مراسلة مدير النظام</a>
        </nav>
        </div>
        """,
        1
    )

    body = (
        profile
        + "<h3>🔔 تنبيهات الدورات التدريبية</h3>"
        + notifications_html
        + courses_html
        + ratings_html
        + performance_review_html
        + training_record_html
        + "<h3>الحضور</h3>"
        + attendance_table
        + "<h3>التعاميم</h3>"
        + messages_html
        + message_box
    )

    return page(
        "بوابة الموظف",
        body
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
