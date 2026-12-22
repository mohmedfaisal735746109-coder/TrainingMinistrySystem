import os
from datetime import datetime
from functools import wraps
from html import escape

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

        # ----------------------------------------------------
        # الموظفون
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # الدورات
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # التعاميم
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # الحضور
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # الاحتياجات التدريبية
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # تنبيهات الدورات
        # ----------------------------------------------------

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

        # إضافة employee_id للجدول القديم إن كان موجوداً
        cursor.execute(
            """
            ALTER TABLE notifications
            ADD COLUMN IF NOT EXISTS employee_id INTEGER
            """
        )

        # ----------------------------------------------------
        # تسجيلات الدورات
        # ----------------------------------------------------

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

        # ----------------------------------------------------
        # إضافة حالة التسجيل للجدول القديم
        # ----------------------------------------------------

        cursor.execute(
            """
            ALTER TABLE course_registrations
            ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'قيد المراجعة'
            """
        )

        # تحديث أي سجلات قديمة ليس لها حالة
        cursor.execute(
            """
            UPDATE course_registrations
            SET status='قيد المراجعة'
            WHERE status IS NULL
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

.status-pending{
    background:#fff2cc;
    border-right:6px solid #d49a00;
}

.status-approved{
    background:#e9f7ef;
    border-right:6px solid #2f6f3e;
}

.status-rejected{
    background:#fff1f0;
    border-right:6px solid #b42318;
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
# أدوات مساعدة
# ============================================================

def safe(value):

    if value is None:
        return ""

    return escape(
        str(value),
        quote=True
    )


def now_text():

    return datetime.now().strftime(
        "%Y-%m-%d %H:%M"
    )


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
            f"<div class='alert'>{safe(message)}</div>"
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
                    <small>{safe(error)}</small>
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

    if session.get("role") == "admin":

        return redirect(
            url_for("admin_dashboard")
        )

    if session.get("role") == "employee":

        return redirect(
            url_for("employee_portal")
        )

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
                    {safe(row["name"])}
                </td>

                <td>
                    {safe(row["department"] or "")}
                </td>

                <td>
                    {safe(row["job"] or "")}
                </td>

                <td>
                    {safe(row["username"] or "")}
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
            DELETE FROM notifications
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

        if seats < 0:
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
                    created_at,
                    employee_id
                )
                VALUES(
                    ?,
                    ?,
                    ?,
                    NULL
                )
                """,
                (
                    "📢 دورة تدريبية جديدة",
                    notification_body,
                    now_text()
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
                AND cr.status='مقبول'
            ) AS registered_count,
            (
                SELECT COUNT(*)
                FROM course_registrations cr2
                WHERE cr2.course_id=c.id
                AND cr2.status='قيد المراجعة'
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
                <th>المقبولون</th>
                <th>طلبات قيد المراجعة</th>
                <th>الإجراءات</th>
            </tr>
    """

    if rows:

        for row in rows:

            table += f"""
            <tr>

                <td>
                    {safe(row["title"])}
                </td>

                <td>
                    {safe(row["trainer"] or "")}
                </td>

                <td>
                    {safe(row["start_date"] or "")}
                </td>

                <td>
                    {safe(row["end_date"] or "")}
                </td>

                <td>
                    {safe(row["place"] or "")}
                </td>

                <td>
                    {row["seats"] or 0}
                </td>

                <td>
                    {row["registered_count"] or 0}
                </td>

                <td>
                    {row["pending_count"] or 0}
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
                            👥 طلبات التسجيل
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
                            onsubmit="return confirm('هل أنت متأكد من حذف هذه الدورة؟ سيتم حذف سجلات الحضور وتسجيلات الموظفين المرتبطة بها أيضاً.');"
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

            <td colspan="9">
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

        if seats < 0:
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
                value="{safe(course["title"] or "")}"
                required
            >

            <label>
                المدرب
            </label>

            <input
                name="trainer"
                value="{safe(course["trainer"] or "")}"
            >

            <label>
                تاريخ بداية الدورة
            </label>

            <input
                type="date"
                name="start"
                value="{safe(course["start_date"] or "")}"
            >

            <label>
                تاريخ نهاية الدورة
            </label>

            <input
                type="date"
                name="end"
                value="{safe(course["end_date"] or "")}"
            >

            <label>
                مكان التدريب
            </label>

            <input
                name="place"
                value="{safe(course["place"] or "")}"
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

        cursor.execute(
            """
            DELETE FROM course_registrations
            WHERE course_id=%s
            """,
            (course_id,)
        )

        cursor.execute(
            """
            DELETE FROM attendance
            WHERE course_id=%s
            """,
            (course_id,)
        )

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
# عرض طلبات التسجيل في الدورة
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
        ORDER BY cr.id DESC
        """,
        (course_id,)
    )

    approved_count = sum(
        1
        for row in rows
        if (row["status"] or "قيد المراجعة") == "مقبول"
    )

    pending_count = sum(
        1
        for row in rows
        if (row["status"] or "قيد المراجعة") == "قيد المراجعة"
    )

    rejected_count = sum(
        1
        for row in rows
        if (row["status"] or "قيد المراجعة") == "مرفوض"
    )

    table = f"""
    <div class="card">

        <h3>
            👥 طلبات التسجيل في الدورة
        </h3>

        <p>
            الدورة:
            <strong>{safe(course["title"])}</strong>
        </p>

        <p>
            عدد المقاعد:
            <strong>{course["seats"] or 0}</strong>
        </p>

        <p>
            المقبولون:
            <strong>{approved_count}</strong>
            |
            قيد المراجعة:
            <strong>{pending_count}</strong>
            |
            المرفوضون:
            <strong>{rejected_count}</strong>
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

            status = (
                row["status"]
                or "قيد المراجعة"
            )

            if status == "مقبول":
                status_class = "status-approved"

            elif status == "مرفوض":
                status_class = "status-rejected"

            else:
                status_class = "status-pending"

            actions = ""

            if status == "قيد المراجعة":

                actions = f"""
                <div
                    style="
                        display:flex;
                        gap:8px;
                        flex-wrap:wrap;
                    "
                >

                    <form
                        method="post"
                        action="/courses/registrations/status/{row["id"]}"
                        style="margin:0"
                    >

                        <input
                            type="hidden"
                            name="status"
                            value="مقبول"
                        >

                        <button
                            type="submit"
                            style="background:#2f6f3e;"
                        >
                            ✅ موافقة
                        </button>

                    </form>

                    <form
                        method="post"
                        action="/courses/registrations/status/{row["id"]}"
                        style="margin:0"
                    >

                        <input
                            type="hidden"
                            name="status"
                            value="مرفوض"
                        >

                        <button
                            type="submit"
                            style="background:#b42318;"
                        >
                            ❌ رفض
                        </button>

                    </form>

                </div>
                """

            elif status == "مقبول":

                actions = """
                <span>
                    تم قبول التسجيل
                </span>
                """

            else:

                actions = """
                <span>
                    تم رفض التسجيل
                </span>
                """

            table += f"""
            <tr>

                <td>
                    {index}
                </td>

                <td>
                    {safe(row["name"])}
                </td>

                <td>
                    {safe(row["department"] or "")}
                </td>

                <td>
                    {safe(row["job"] or "")}
                </td>

                <td>
                    {safe(row["phone"] or "")}
                </td>

                <td>
                    {safe(row["username"] or "")}
                </td>

                <td>
                    {safe(row["registered_at"])}
                </td>

                <td>

                    <div
                        class="alert {status_class}"
                        style="margin:0;"
                    >
                        {safe(status)}
                    </div>

                </td>

                <td>
                    {actions}
                </td>

            </tr>
            """

    else:

        table += """
        <tr>

            <td colspan="9">
                لا يوجد موظفون قدموا طلبات تسجيل في هذه الدورة حتى الآن.
            </td>

        </tr>
        """

    table += "</table>"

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
# الموافقة أو رفض طلب التسجيل
# ============================================================

@app.route(
    "/courses/registrations/status/<int:registration_id>",
    methods=["POST"]
)
@admin_required
def update_registration_status(registration_id):

    new_status = request.form.get(
        "status",
        ""
    ).strip()

    if new_status not in (
        "مقبول",
        "مرفوض"
    ):

        flash(
            "حالة التسجيل غير صحيحة."
        )

        return redirect(
            url_for("courses")
        )

    registration = q(
        """
        SELECT
            cr.*,
            c.title AS course_title,
            c.seats AS seats,
            e.name AS employee_name,
            e.id AS employee_id
        FROM course_registrations cr
        JOIN courses c
            ON c.id=cr.course_id
        JOIN employees e
            ON e.id=cr.employee_id
        WHERE cr.id=?
        """,
        (registration_id,),
        one=True
    )

    if not registration:

        flash(
            "طلب التسجيل المطلوب غير موجود."
        )

        return redirect(
            url_for("courses")
        )

    current_status = (
        registration["status"]
        or "قيد المراجعة"
    )

    if current_status != "قيد المراجعة":

        flash(
            f"تمت معالجة طلب الموظف مسبقاً وحالته الحالية: {current_status}."
        )

        return redirect(
            url_for(
                "course_registrations",
                course_id=registration["course_id"]
            )
        )

    # --------------------------------------------------------
    # عند الموافقة: التأكد من عدم امتلاء المقاعد
    # --------------------------------------------------------

    if new_status == "مقبول":

        seats = int(
            registration["seats"]
            or 0
        )

        if seats > 0:

            count_row = q(
                """
                SELECT COUNT(*) AS total
                FROM course_registrations
                WHERE course_id=?
                AND status='مقبول'
                """,
                (
                    registration["course_id"],
                ),
                one=True
            )

            approved_count = int(
                count_row["total"]
                or 0
            )

            if approved_count >= seats:

                flash(
                    "لا يمكن الموافقة على هذا الطلب لأن عدد المقاعد المحددة للدورة مكتمل."
                )

                return redirect(
                    url_for(
                        "course_registrations",
                        course_id=registration["course_id"]
                    )
                )

    # --------------------------------------------------------
    # تحديث حالة الطلب
    # --------------------------------------------------------

    q(
        """
        UPDATE course_registrations
        SET status=?
        WHERE id=?
        """,
        (
            new_status,
            registration_id
        ),
        commit=True
    )

    # --------------------------------------------------------
    # إشعار الموظف
    # --------------------------------------------------------

    if new_status == "مقبول":

        notification_title = (
            "✅ تم قبول تسجيلك في الدورة"
        )

        notification_body = (
            f"تمت الموافقة على تسجيلك في دورة "
            f"«{registration['course_title']}»."
        )

        flash(
            f"تم قبول تسجيل {registration['employee_name']} في الدورة."
        )

    else:

        notification_title = (
            "❌ تم رفض تسجيلك في الدورة"
        )

        notification_body = (
            f"تم رفض طلب تسجيلك في دورة "
            f"«{registration['course_title']}»."
        )

        flash(
            f"تم رفض تسجيل {registration['employee_name']} في الدورة."
        )

    q(
        """
        INSERT INTO notifications(
            title,
            body,
            created_at,
            employee_id
        )
        VALUES(
            ?,
            ?,
            ?,
            ?
        )
        """,
        (
            notification_title,
            notification_body,
            now_text(),
            registration["employee_id"]
        ),
        commit=True
    )

    return redirect(
        url_for(
            "course_registrations",
            course_id=registration["course_id"]
        )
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
        SELECT *
        FROM course_registrations
        WHERE employee_id=?
        AND course_id=?
        """,
        (
            employee_id,
            course_id
        ),
        one=True
    )

    if existing:

        existing_status = (
            existing["status"]
            or "قيد المراجعة"
        )

        if existing_status == "مقبول":

            flash(
                "تمت الموافقة على تسجيلك في هذه الدورة بالفعل."
            )

        elif existing_status == "قيد المراجعة":

            flash(
                "تم إرسال طلب التسجيل للمدير للموافقة أو الرفض."
            )

        elif existing_status == "مرفوض":

            flash(
                "تم رفض طلب تسجيلك في هذه الدورة."
            )

        else:

            flash(
                "لديك طلب تسجيل سابق في هذه الدورة."
            )

        return redirect(
            url_for("employee_portal")
        )

    # --------------------------------------------------------
    # المقاعد هنا تتحقق من المقبولين فقط
    # --------------------------------------------------------

    seats = int(
        course["seats"]
        or 0
    )

    if seats > 0:

        count_row = q(
            """
            SELECT COUNT(*) AS total
            FROM course_registrations
            WHERE course_id=?
            AND status='مقبول'
            """,
            (course_id,),
            one=True
        )

        approved_count = int(
            count_row["total"]
            or 0
        )

        if approved_count >= seats:

            flash(
                "عدد المقاعد في الدورة مكتمل، نتمنى لك التوفيق في دورة أخرى."
            )

            return redirect(
                url_for("employee_portal")
            )

    # --------------------------------------------------------
    # إنشاء طلب تسجيل قيد المراجعة
    # --------------------------------------------------------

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
                ?
            )
            """,
            (
                employee_id,
                course_id,
                now_text(),
                "قيد المراجعة"
            ),
            commit=True
        )

        flash(
            "تم إرسال طلب التسجيل للمدير للموافقة أو الرفض لتسجيلك في الدورة."
        )

    except Exception:

        flash(
            "تعذر إرسال طلب التسجيل. ربما تم إرسال الطلب مسبقاً."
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
        SELECT id, status
        FROM course_registrations
        WHERE employee_id=?
        AND course_id=?
        """,
        (
            employee_id,
            course_id
        ),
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
        (
            employee_id,
            course_id
        ),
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
            {safe(employee["name"])}
        </option>
        """

    course_options = ""

    for course in course_rows:

        course_options += f"""
        <option value="{course["id"]}">
            {safe(course["title"])}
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
                    {safe(row["employee"])}
                </td>

                <td>
                    {safe(row["course"])}
                </td>

                <td>
                    {safe(row["status"])}
                </td>

                <td>
                    {safe(row["date"])}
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
                    now_text()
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
                    {safe(row["title"])}
                </h3>

                <p>
                    {safe(row["body"])}
                </p>

                <small>
                    {safe(row["created_at"])}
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
                    now_text()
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
                    {safe(row["course_name"])}
                </td>

                <td>
                    {safe(row["priority"] or "")}
                </td>

                <td>
                    {safe(row["reason"] or "")}
                </td>

                <td>
                    {safe(row["notes"] or "")}
                </td>

                <td>
                    {safe(row["status"] or "جديد")}
                </td>

                <td>
                    {safe(row["created_at"])}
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
                    {safe(row["employee"])}
                </td>

                <td>
                    {safe(row["department"] or "")}
                </td>

                <td>
                    {safe(row["job"] or "")}
                </td>

                <td>
                    {safe(row["course_name"])}
                </td>

                <td>
                    {safe(row["priority"] or "")}
                </td>

                <td>
                    {safe(row["reason"] or "")}
                </td>

                <td>
                    {safe(row["notes"] or "")}
                </td>

                <td>
                    {safe(current_status)}
                </td>

                <td>
                    {safe(row["created_at"])}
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

    # --------------------------------------------------------
    # الحضور
    # --------------------------------------------------------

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

    # --------------------------------------------------------
    # التعاميم
    # --------------------------------------------------------

    message_rows = q(
        """
        SELECT *
        FROM messages
        ORDER BY id DESC
        """
    )

    # --------------------------------------------------------
    # تنبيهات الدورات
    # تشمل التنبيهات العامة وتنبيهات هذا الموظف
    # --------------------------------------------------------

    notification_rows = q(
        """
        SELECT *
        FROM notifications
        WHERE employee_id IS NULL
        OR employee_id=?
        ORDER BY id DESC
        LIMIT 20
        """,
        (employee_id,)
    )

    # --------------------------------------------------------
    # الدورات وحالة التسجيل
    # --------------------------------------------------------

    course_rows = q(
        """
        SELECT
            c.*,

            (
                SELECT COUNT(*)
                FROM course_registrations cr_count
                WHERE cr_count.course_id=c.id
                AND cr_count.status='مقبول'
            ) AS registered_count,

            (
                SELECT COUNT(*)
                FROM course_registrations cr_pending
                WHERE cr_pending.course_id=c.id
                AND cr_pending.status='قيد المراجعة'
            ) AS pending_count,

            (
                SELECT cr_exists.status
                FROM course_registrations cr_exists
                WHERE cr_exists.course_id=c.id
                AND cr_exists.employee_id=?
                LIMIT 1
            ) AS registration_status

        FROM courses c
        ORDER BY c.id DESC
        """,
        (employee_id,)
    )

    # --------------------------------------------------------
    # جدول الحضور
    # --------------------------------------------------------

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
                    {safe(row["course"])}
                </td>

                <td>
                    {safe(row["status"])}
                </td>

                <td>
                    {safe(row["date"])}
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

    # --------------------------------------------------------
    # التعاميم
    # --------------------------------------------------------

    messages_html = ""

    if message_rows:

        for message in message_rows:

            messages_html += f"""
            <div class="card">

                <h3>
                    {safe(message["title"])}
                </h3>

                <p>
                    {safe(message["body"])}
                </p>

                <small>
                    {safe(message["created_at"])}
                </small>

            </div>
            """

    else:

        messages_html = """
        <div class="empty">
            لا توجد تعاميم حالياً.
        </div>
        """

    # --------------------------------------------------------
    # تنبيهات الدورات
    # --------------------------------------------------------

    notifications_html = ""

    if notification_rows:

        for notification in notification_rows:

            notifications_html += f"""
            <div
                class="alert"
                style="
                    background:#eaf0f5;
                    border-right:6px solid #123b5d;
                "
            >

                <strong>
                    {safe(notification["title"])}
                </strong>

                <br>

                {safe(notification["body"])}

                <br>

                <small>
                    {safe(notification["created_at"])}
                </small>

            </div>
            """

    else:

        notifications_html = """
        <div class="empty">
            لا توجد دورات تدريبية جديدة حالياً.
        </div>
        """

    # --------------------------------------------------------
    # الدورات والتسجيل
    # --------------------------------------------------------

    courses_html = """
    <h3>
        📚 الدورات التدريبية المتاحة والتسجيل
    </h3>

    <div class="card">

        <p>
            يمكنك الاطلاع على بيانات كل دورة ثم إرسال طلب التسجيل.
            بعد إرسال الطلب سيقوم المدير بمراجعته والموافقة أو الرفض.
        </p>

    </div>
    """

    if course_rows:

        for course in course_rows:

            registered_count = int(
                course["registered_count"]
                or 0
            )

            pending_count = int(
                course["pending_count"]
                or 0
            )

            seats = int(
                course["seats"]
                or 0
            )

            registration_status = (
                course["registration_status"]
                or ""
            )

            # ------------------------------------------------
            # حالة الموظف
            # ------------------------------------------------

            if registration_status == "مقبول":

                action_html = """
                <div
                    class="alert status-approved"
                >
                    ✅ تمت الموافقة على تسجيلك في هذه الدورة.
                </div>

                <form
                    method="post"
                    action="/courses/unregister/COURSE_ID"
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

                action_html = action_html.replace(
                    "COURSE_ID",
                    str(course["id"])
                )

            elif registration_status == "قيد المراجعة":

                action_html = """
                <div
                    class="alert status-pending"
                >
                    ⏳ تم إرسال طلب التسجيل للمدير للموافقة أو الرفض لتسجيلك في الدورة.
                </div>
                """

            elif registration_status == "مرفوض":

                action_html = """
                <div
                    class="alert status-rejected"
                >
                    ❌ تم رفض طلب تسجيلك في هذه الدورة.
                </div>
                """

            elif seats > 0 and registered_count >= seats:

                action_html = """
                <div
                    class="alert status-rejected"
                >
                    ❌ عدد المقاعد في الدورة مكتمل، نتمنى لك التوفيق في دورة أخرى.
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
                        📝 تسجيل في الدورة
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
                    {safe(course["title"])}
                </h3>

                <p>
                    <strong>المدرب:</strong>
                    {safe(course["trainer"] or "غير محدد")}
                </p>

                <p>
                    <strong>تاريخ البداية:</strong>
                    {safe(course["start_date"] or "غير محدد")}

                    <br>

                    <strong>تاريخ النهاية:</strong>
                    {safe(course["end_date"] or "غير محدد")}
                </p>

                <p>
                    <strong>المكان:</strong>
                    {safe(course["place"] or "غير محدد")}

                    <br>

                    <strong>عدد المقاعد:</strong>
                    {seats_text}

                    <br>

                    <strong>المقبولون:</strong>
                    {registered_count}

                    <br>

                    <strong>طلبات قيد المراجعة:</strong>
                    {pending_count}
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

    # --------------------------------------------------------
    # بيانات الموظف
    # --------------------------------------------------------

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
            مرحباً {safe(employee_name)}
        </h3>

        <p>
            {safe(department)} - {safe(job)}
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
