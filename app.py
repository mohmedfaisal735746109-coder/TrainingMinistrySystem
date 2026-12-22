import os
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
            CREATE TABLE IF NOT EXISTS attendance(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                course_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                date TEXT NOT NULL
            )
            """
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

            <a href="/training-needs/admin">
                استبانة الاحتياج التدريبي
            </a>

            <a href="/evaluations">
                تقييم الموظفين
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

    return page(
        "الحضور والغياب",
        form + table
    )


# ============================================================
# تقييم الموظفين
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

    return page(
        "التعاميم والتواصل",
        form + items
    )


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

            registration_status = (
                course["registration_status"]
                or ""
            )

            if registration_status == "approved":

                action_html = f"""
                <div
                    class="alert"
                    style="background:#e9f7ef;border-right:6px solid #2f6f3e;"
                >
                    ✅ تمت الموافقة على تسجيلك في هذه الدورة.
                </div>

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

    </div>
    """

    body = (
        profile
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
