import os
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

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS direct_messages(
                id SERIAL PRIMARY KEY,
                employee_id INTEGER NOT NULL,
                sender_role TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL,
                is_read INTEGER NOT NULL DEFAULT 0
            )
        """)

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

            <a href="/employee/evaluations">
                تقييماتي قبل وبعد الدورات
            </a>

            <a href="/employee/course-attendance">
                حافظة حضور الدورة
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

@app.route("/employee")
@emp_required
def employee_portal():

    employee_id = session.get("employee_id")
    employee = q(
        "SELECT id, name, department, job FROM employees WHERE id=?",
        (employee_id,),
        one=True
    )
    if not employee:
        session.clear()
        return redirect(url_for("employee_login"))

    cards = [
        ("/training-needs", "استبانة الاحتياج التدريبي", "إرسال احتياجاتك التدريبية"),
        ("/employee/courses", "الدورات المتوفرة", "استعراض الدورات وطلب الالتحاق"),
        ("/employee/evaluations", "تقييماتي قبل وبعد الدورات", "متابعة تقييماتك التدريبية"),
        ("/employee/course-attendance", "حافظة حضور الدورة", "تسجيل ومتابعة الحضور"),
        ("/employee/messages", "مراسلة مدير النظام", "مراسلات مباشرة وخاصة مع المدير"),
        ("/employee/training-record", "سجلي التدريبي", "عرض سجل مشاركاتك التدريبية")
    ]
    body = f'<div class="card"><h3>مرحباً {employee["name"]}</h3><p>الإدارة: {employee["department"] or ""} | المسمى: {employee["job"] or ""}</p></div><div class="grid">'
    for href, title, description in cards:
        body += f'<a class="card" href="{href}" style="display:block;color:#123b5d;text-decoration:none"><h3>{title}</h3><p>{description}</p><strong>فتح ←</strong></a>'
    body += '</div>'
    return page("بوابة الموظف", body)



# ============================================================
# صفحات بوابة الموظف: الدورات والتقييمات والسجل والمراسلات
# ============================================================

@app.route("/employee/courses")
@emp_required
def employee_courses():
    employee_id = session.get("employee_id")
    rows = q("""
        SELECT c.*, cr.status AS registration_status
        FROM courses c
        LEFT JOIN course_registrations cr
          ON cr.course_id=c.id AND cr.employee_id=?
        ORDER BY c.id DESC
    """, (employee_id,))
    body = "<div class='card'><h2>الدورات المتوفرة</h2></div>"
    if not rows:
        body += "<div class='empty'>لا توجد دورات متوفرة حالياً.</div>"
    for row in rows:
        status = row["registration_status"]
        if status == "approved":
            action = "<div class='alert'>تمت الموافقة على تسجيلك.</div>"
        elif status == "pending":
            action = "<div class='alert'>طلبك قيد المراجعة لدى المدير.</div>"
        else:
            action = f"""<form method='post' action='/courses/register/{row["id"]}'><button type='submit'>طلب الالتحاق بالدورة</button></form>"""
        body += f"""<div class='card'><h3>{row["title"]}</h3><p>المدرب: {row["trainer"] or "غير محدد"}<br>من: {row["start_date"] or ""} إلى: {row["end_date"] or ""}<br>المكان: {row["place"] or ""}</p>{action}</div>"""
    return page("الدورات المتوفرة", body)


@app.route("/employee/evaluations")
@emp_required
def employee_evaluations():
    employee_id = session.get("employee_id")
    rows = q("""
        SELECT te.*, c.title AS course_title
        FROM training_evaluations te
        JOIN courses c ON c.id=te.course_id
        WHERE te.employee_id=?
        ORDER BY te.course_id DESC
    """, (employee_id,))
    manager_rows = q("""
        SELECT v.*, c.title AS course_title
        FROM evaluations v JOIN courses c ON c.id=v.course_id
        WHERE v.employee_id=? ORDER BY v.id DESC
    """, (employee_id,))
    body = "<div class='card'><h2>تقييماتي قبل وبعد الدورات</h2></div>"
    if rows:
        for row in rows:
            body += f"""<div class='card'><h3>{row["course_title"]}</h3><p>تقييم قبل الدورة: {row["pre_completed_at"] or "لم يستكمل"}</p><p>تقييم بعد الدورة: {row["post_completed_at"] or "لم يستكمل"}</p><p>تقييم المدير: {row["manager_rating"] or "لم يسجل بعد"}</p><p>{row["manager_notes"] or ""}</p></div>"""
    if manager_rows:
        body += "<h3>تقييم مدير النظام</h3>"
        for row in manager_rows:
            body += f"""<div class='card'><strong>{row["course_title"]}</strong><p>النتيجة: {row["final_score"] if row["final_score"] is not None else ""}/100 - {row["grade"] or ""}</p><p>الحضور: {row["attendance_status"] or ""}</p><p>نقاط القوة: {row["strengths"] or ""}</p><p>الملاحظات: {row["notes"] or ""}</p></div>"""
    if not rows and not manager_rows:
        body += "<div class='empty'>لا توجد تقييمات مسجلة لك حتى الآن.</div>"
    return page("تقييماتي قبل وبعد الدورات", body)


@app.route("/employee/training-record")
@emp_required
def employee_training_record():
    employee_id = session.get("employee_id")
    rows = q("""
        SELECT c.title, c.start_date, c.end_date, cr.status, cr.registered_at
        FROM course_registrations cr JOIN courses c ON c.id=cr.course_id
        WHERE cr.employee_id=? ORDER BY cr.id DESC
    """, (employee_id,))
    body = "<div class='card'><h2>سجلي التدريبي</h2></div>"
    if rows:
        body += "<div style='overflow-x:auto'><table><tr><th>الدورة</th><th>تاريخ البداية</th><th>تاريخ النهاية</th><th>حالة التسجيل</th><th>تاريخ الطلب</th></tr>"
        for row in rows:
            body += f"""<tr><td>{row["title"]}</td><td>{row["start_date"] or ""}</td><td>{row["end_date"] or ""}</td><td>{row["status"]}</td><td>{row["registered_at"]}</td></tr>"""
        body += "</table></div>"
    else:
        body += "<div class='empty'>لا يوجد سجل تدريبي حتى الآن.</div>"
    return page("سجلي التدريبي", body)


@app.route("/employee/messages", methods=["GET", "POST"])
@emp_required
def employee_messages():
    employee_id = session.get("employee_id")
    if request.method == "POST":
        body = request.form.get("body", "").strip()
        if body:
            q("""INSERT INTO direct_messages(employee_id,sender_role,body,created_at)
                 VALUES(?, 'employee', ?, ?)""",
              (employee_id, body, datetime.now().strftime("%Y-%m-%d %H:%M")), commit=True)
            flash("تم إرسال رسالتك إلى مدير النظام.")
        else:
            flash("اكتب نص الرسالة أولاً.")
        return redirect(url_for("employee_messages"))
    rows = q("""SELECT * FROM direct_messages WHERE employee_id=? ORDER BY id""", (employee_id,))
    q("""UPDATE direct_messages SET is_read=1 WHERE employee_id=? AND sender_role='admin'""", (employee_id,), commit=True)
    body = "<div class='card'><h2>مراسلة مدير النظام</h2><p>هذه محادثة خاصة بينك وبين مدير النظام.</p></div>"
    for row in rows:
        who = "أنت" if row["sender_role"] == "employee" else "مدير النظام"
        body += f"""<div class='card'><strong>{who}</strong><p>{row["body"]}</p><small>{row["created_at"]}</small></div>"""
    body += """<div class='form'><form method='post'><label>رسالتك إلى مدير النظام</label><textarea name='body' rows='4' required></textarea><button type='submit'>إرسال الرسالة</button></form></div>"""
    return page("مراسلة مدير النظام", body)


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


        <!-- المراسلات المباشرة مع الموظفين -->

        <div class="card">

            <div class="big">
                💬
            </div>

            <h3>
                رسائل الموظفين الواردة
            </h3>

            <p>
                استقبال رسائل الموظفين والرد عليهم في محادثات مباشرة وخاصة.
            </p>

            <a
                class="btn"
                href="/admin/direct-messages"
            >
                فتح مراسلات الموظفين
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
                href="/evaluations"
            >
                فتح تقييمات الموظفين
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



@app.route("/admin/direct-messages", methods=["GET", "POST"])
@admin_required
def admin_direct_messages():
    if request.method == "POST":
        employee_id = request.form.get("employee_id", "").strip()
        body = request.form.get("body", "").strip()
        if employee_id.isdigit() and body:
            q("""INSERT INTO direct_messages(employee_id,sender_role,body,created_at)
                 VALUES(?, 'admin', ?, ?)""",
              (int(employee_id), body, datetime.now().strftime("%Y-%m-%d %H:%M")), commit=True)
            flash("تم إرسال الرد إلى الموظف.")
        return redirect(url_for("admin_direct_messages"))
    employees_rows = q("""SELECT DISTINCT e.id,e.name FROM employees e
        JOIN direct_messages d ON d.employee_id=e.id ORDER BY e.name""")
    body = "<div class='card'><h2>مراسلات الموظفين المباشرة</h2></div>"
    if not employees_rows:
        body += "<div class='empty'>لا توجد رسائل واردة من الموظفين.</div>"
    for emp in employees_rows:
        rows = q("SELECT * FROM direct_messages WHERE employee_id=? ORDER BY id", (emp["id"],))
        q("UPDATE direct_messages SET is_read=1 WHERE employee_id=? AND sender_role='employee'", (emp["id"],), commit=True)
        body += f"""<div class='card'><h3>{emp["name"]}</h3>"""
        for row in rows:
            who = "الموظف" if row["sender_role"] == "employee" else "مدير النظام"
            body += f"""<p><strong>{who}:</strong> {row["body"]} <small>{row["created_at"]}</small></p>"""
        body += f"""<form method='post'><input type='hidden' name='employee_id' value='{emp["id"]}'><textarea name='body' rows='3' placeholder='اكتب ردك للموظف' required></textarea><button type='submit'>إرسال الرد</button></form></div>"""
    return page("مراسلات الموظفين", body)


# ============================================================
# إدارة استبانة الاحتياج التدريبي لمدير النظام
# ============================================================

@app.route(
    "/training-needs/admin",
    methods=["GET", "POST"]
)
@admin_required
def admin_training_needs():

    if request.method == "POST":
        need_id = request.form.get("need_id", "").strip()
        status = request.form.get("status", "").strip()

        allowed_statuses = [
            "جديد",
            "قيد المراجعة",
            "معتمد",
            "مرفوض"
        ]

        if not need_id.isdigit() or status not in allowed_statuses:
            flash("بيانات تحديث الاستبانة غير صحيحة.")
        else:
            q(
                """
                UPDATE training_needs
                SET status=?
                WHERE id=?
                """,
                (status, int(need_id)),
                commit=True
            )
            flash("تم تحديث حالة طلب الاحتياج التدريبي.")

        return redirect(url_for("admin_training_needs"))

    rows = q(
        """
        SELECT
            tn.id,
            tn.employee_id,
            tn.course_name,
            tn.priority,
            tn.reason,
            tn.notes,
            tn.status,
            tn.created_at,
            e.name AS employee_name,
            e.department AS department
        FROM training_needs tn
        LEFT JOIN employees e ON e.id = tn.employee_id
        ORDER BY tn.id DESC
        """
    )

    body = """
    <div class="card">
        <h2>📋 إدارة استبانة الاحتياج التدريبي</h2>
        <p>استعراض احتياجات الموظفين التدريبية ومراجعتها وتحديث حالتها.</p>
    </div>
    """

    if rows:
        body += """
        <div style="overflow-x:auto">
        <table>
            <tr>
                <th>الموظف</th>
                <th>الإدارة</th>
                <th>الدورة المطلوبة</th>
                <th>الأولوية</th>
                <th>المبرر</th>
                <th>ملاحظات</th>
                <th>تاريخ الإرسال</th>
                <th>الحالة والإجراء</th>
            </tr>
        """
        for row in rows:
            need_id = int(row["id"])
            current_status = row["status"] or "جديد"
            options = ""
            for item in ["جديد", "قيد المراجعة", "معتمد", "مرفوض"]:
                selected = "selected" if current_status == item else ""
                options += f'<option value="{item}" {selected}>{item}</option>'

            body += f"""
            <tr>
                <td>{row["employee_name"] or "موظف غير معروف"}</td>
                <td>{row["department"] or ""}</td>
                <td>{row["course_name"] or ""}</td>
                <td>{row["priority"] or ""}</td>
                <td>{row["reason"] or ""}</td>
                <td>{row["notes"] or ""}</td>
                <td>{row["created_at"] or ""}</td>
                <td>
                    <form method="post" action="/training-needs/admin" style="margin:0;min-width:145px">
                        <input type="hidden" name="need_id" value="{need_id}">
                        <select name="status">{options}</select>
                        <button type="submit">حفظ الحالة</button>
                    </form>
                </td>
            </tr>
            """
        body += "</table></div>"
    else:
        body += """
        <div class="empty">
            لا توجد استجابات لاستبانة الاحتياج التدريبي حتى الآن.
        </div>
        """

    return page("إدارة استبانة الاحتياج التدريبي", body)


# ============================================================
# استبانة الاحتياج التدريبي للموظف
# ============================================================

@app.route(
    "/training-needs",
    methods=["GET", "POST"]
)
@emp_required
def training_needs():

    employee_id = session.get("employee_id")
    employee = q(
        "SELECT id, name, department, job FROM employees WHERE id=?",
        (employee_id,),
        one=True
    )

    if not employee:
        session.clear()
        return redirect(url_for("employee_login"))

    if request.method == "POST":
        course_names = request.form.getlist("course_name")
        priorities = request.form.getlist("priority")
        reasons = request.form.getlist("reason")
        notes = request.form.getlist("notes")
        saved_count = 0

        for index, raw_name in enumerate(course_names):
            course_name = (raw_name or "").strip()
            if not course_name:
                continue

            priority = priorities[index].strip() if index < len(priorities) else ""
            reason = reasons[index].strip() if index < len(reasons) else ""
            note = notes[index].strip() if index < len(notes) else ""

            q(
                """
                INSERT INTO training_needs(
                    employee_id, course_name, priority, reason,
                    notes, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    employee_id, course_name, priority, reason,
                    note, "جديد", datetime.now().strftime("%Y-%m-%d %H:%M")
                ),
                commit=True
            )
            saved_count += 1

        if saved_count:
            flash("تم إرسال استبانة الاحتياج التدريبي بنجاح.")
        else:
            flash("يرجى إدخال اسم دورة تدريبية واحدة على الأقل.")
        return redirect(url_for("training_needs"))

    previous = q(
        """
        SELECT course_name, priority, reason, notes, status, created_at
        FROM training_needs
        WHERE employee_id=?
        ORDER BY id DESC
        """,
        (employee_id,)
    )

    body = f"""
    <div class="card">
        <h2>استبانة الاحتياج التدريبي</h2>
        <p>الموظف: {employee['name']}</p>
        <p>الإدارة: {employee.get('department') or ''}</p>
        <p>يرجى تحديد الدورات والبرامج التدريبية التي تحتاجها لتطوير مهاراتك.</p>
    </div>
    <div class="card">
        <form method="post" action="/training-needs" id="training-needs-form">
            <div id="needs-rows">
                <div class="need-row" style="border:1px solid #ddd;border-radius:10px;padding:15px;margin-bottom:12px">
                    <label>الدورة التدريبية المطلوبة</label>
                    <input name="course_name" required placeholder="اكتب اسم الدورة">
                    <label>الأولوية</label>
                    <select name="priority">
                        <option value="عالية">عالية</option>
                        <option value="متوسطة" selected>متوسطة</option>
                        <option value="منخفضة">منخفضة</option>
                    </select>
                    <label>سبب الاحتياج التدريبي</label>
                    <textarea name="reason" rows="3" placeholder="وضح سبب احتياجك للدورة"></textarea>
                    <label>ملاحظات إضافية</label>
                    <textarea name="notes" rows="2" placeholder="ملاحظات (اختياري)"></textarea>
                </div>
            </div>
            <button type="button" class="btn" onclick="addNeedRow()">إضافة دورة أخرى</button>
            <button type="submit">إرسال الاستبانة</button>
        </form>
    </div>
    <script>
    function addNeedRow() {{
        const container = document.getElementById('needs-rows');
        const row = document.createElement('div');
        row.className = 'need-row';
        row.style.cssText = 'border:1px solid #ddd;border-radius:10px;padding:15px;margin-bottom:12px';
        row.innerHTML = '<label>الدورة التدريبية المطلوبة</label><input name="course_name" required placeholder="اكتب اسم الدورة"><label>الأولوية</label><select name="priority"><option value="عالية">عالية</option><option value="متوسطة" selected>متوسطة</option><option value="منخفضة">منخفضة</option></select><label>سبب الاحتياج التدريبي</label><textarea name="reason" rows="3"></textarea><label>ملاحظات إضافية</label><textarea name="notes" rows="2"></textarea><button type="button" onclick="this.parentElement.remove()">حذف هذه الدورة</button>';
        container.appendChild(row);
    }}
    </script>
    """

    if previous:
        body += """
        <div class="card">
            <h3>استجاباتك السابقة</h3>
            <div style="overflow-x:auto"><table>
            <tr><th>الدورة المطلوبة</th><th>الأولوية</th><th>الحالة</th><th>تاريخ الإرسال</th></tr>
        """
        for item in previous:
            body += f"""
            <tr>
                <td>{item['course_name'] or ''}</td>
                <td>{item['priority'] or ''}</td>
                <td>{item['status'] or 'جديد'}</td>
                <td>{item['created_at'] or ''}</td>
            </tr>
            """
        body += "</table></div></div>"

    body += '<div style="margin:12px 0"><a class="btn" href="/employee">العودة إلى بوابة الموظف</a></div>'
    return page("استبانة الاحتياج التدريبي", body)
