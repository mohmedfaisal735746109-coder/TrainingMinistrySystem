import os
import sqlite3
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
# محاولة تشغيل PostgreSQL إذا كان DATABASE_URL موجوداً
# وإذا لم يكن موجوداً يتم استخدام SQLite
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
    "1234"
)


# ============================================================
# الاتصال بقاعدة البيانات
# ============================================================

def conn():
    """
    إذا كان DATABASE_URL موجوداً و psycopg2 مثبتاً:
    يستخدم PostgreSQL.

    وإلا:
    يستخدم SQLite.
    """

    if DB_URL and psycopg2:
        connection = psycopg2.connect(DB_URL)
        return connection, True

    connection = sqlite3.connect(
        os.path.join(BASE_DIR, "training.db")
    )

    connection.row_factory = sqlite3.Row

    return connection, False


# ============================================================
# تنفيذ استعلامات قاعدة البيانات
# ============================================================

def q(sql, params=(), one=False, commit=False):
    """
    تنفيذ استعلام على PostgreSQL أو SQLite.

    one=True:
        يعيد صفاً واحداً.

    one=False:
        يعيد جميع الصفوف.

    commit=True:
        يحفظ التغييرات.
    """

    connection, is_postgres = conn()

    try:
        if is_postgres:
            cursor = connection.cursor(
                cursor_factory=RealDictCursor
            )

            sql = sql.replace("?", "%s")

        else:
            cursor = connection.cursor()

        cursor.execute(sql, params)

        if one:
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
        try:
            cursor.close()
        except Exception:
            pass

        connection.close()


# ============================================================
# إنشاء الجداول
# ============================================================

def init_db():

    connection, is_postgres = conn()

    try:

        cursor = connection.cursor()

        if is_postgres:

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

        else:

            cursor.executescript(
                """
                CREATE TABLE IF NOT EXISTS employees(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    department TEXT,
                    job TEXT,
                    phone TEXT,
                    username TEXT UNIQUE,
                    password_hash TEXT
                );

                CREATE TABLE IF NOT EXISTS courses(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    trainer TEXT,
                    start_date TEXT,
                    end_date TEXT,
                    place TEXT,
                    seats INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS messages(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS attendance(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    employee_id INTEGER NOT NULL,
                    course_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    date TEXT NOT NULL
                );
                """
            )

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        try:
            cursor.close()
        except Exception:
            pass

        connection.close()


# ============================================================
# إنشاء حساب مدير النظام
# ============================================================

def seed_admin():

    # البحث عن الحساب القديم admin
    old_admin = q(
        "SELECT id FROM employees WHERE username=?",
        ("admin",),
        one=True
    )

    if old_admin:

        # التأكد أولاً أن البريد غير مستخدم من سجل آخر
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
                SET username=?
                WHERE id=?
                """,
                (
                    ADMIN_EMAIL,
                    old_admin["id"]
                ),
                commit=True
            )

        return

    # إذا كان حساب المدير موجوداً بالفعل فلا ننشئ حساباً جديداً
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
        return

    password_hash = generate_password_hash(
        ADMIN_PASSWORD
    )

    connection, is_postgres = conn()

    try:

        cursor = connection.cursor()

        sql = """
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
        """

        if is_postgres:
            sql = sql.replace("?", "%s")

        cursor.execute(
            sql,
            (
                "مدير النظام",
                "مدير إدارة التدريب والتأهيل",
                ADMIN_EMAIL,
                password_hash
            )
        )

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        try:
            cursor.close()
        except Exception:
            pass

        connection.close()


# ============================================================
# تهيئة قاعدة البيانات عند تشغيل التطبيق
# ============================================================

init_db()
seed_admin()


# ============================================================
# CSS
# ============================================================

CSS = """
*{
    box-sizing:border-box;
}

body{
    font-family:Arial,sans-serif;
    background:#f4f7fa;
    margin:0;
    direction:rtl;
    color:#17212b;
}

header{
    background:#123b5d;
    color:#fff;
    padding:22px;
    text-align:center;
}

header h1{
    margin:0 0 8px 0;
}

nav{
    background:#fff;
    padding:12px;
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
}

main{
    max-width:1100px;
    margin:24px auto;
    padding:0 14px;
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
    font-size:30px;
    font-weight:bold;
    color:#123b5d;
}

input,
textarea,
select{
    width:100%;
    padding:11px;
    margin:6px 0 13px;
    border:1px solid #ccd5dd;
    border-radius:7px;
    background:#fff;
}

button,
.btn{
    background:#123b5d;
    color:#fff;
    border:0;
    border-radius:7px;
    padding:11px 17px;
    cursor:pointer;
    text-decoration:none;
    display:inline-block;
}

button:hover,
.btn:hover{
    opacity:.92;
}

table{
    width:100%;
    border-collapse:collapse;
    background:#fff;
    margin-bottom:20px;
}

th,
td{
    padding:11px;
    border-bottom:1px solid #e1e5e8;
    text-align:right;
}

th{
    background:#eaf0f5;
}

.alert{
    background:#fff2cc;
    padding:12px;
    border-radius:8px;
    margin-bottom:12px;
}

.empty{
    background:#fff;
    padding:20px;
    border-radius:10px;
    text-align:center;
    color:#666;
}

.login-box{
    max-width:430px;
    margin:30px auto;
}

.small{
    color:#666;
    font-size:13px;
}

@media(max-width:650px){

    nav a{
        display:inline-block;
        margin:5px 3px;
        font-size:13px;
    }

    th,
    td{
        font-size:13px;
        padding:8px;
    }

    main{
        padding:0 10px;
    }
}
"""


# ============================================================
# صفحة عامة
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
    <style>
    {{ css|safe }}
    </style>

    <header>
        <h1>نظام إدارة التدريب والتأهيل</h1>
        <div>وزارة التعليم العالي والبحث العلمي</div>
    </header>

    <nav>

        {% if session.get('role') == 'admin' %}

            <a href="/">الرئيسية</a>
            <a href="/employees">الموظفون</a>
            <a href="/courses">الدورات</a>
            <a href="/attendance">الحضور</a>
            <a href="/messages">التعاميم</a>
            <a href="/logout">خروج</a>

        {% elif session.get('role') == 'employee' %}

            <a href="/employee">بوابتي</a>
            <a href="/logout">خروج</a>

        {% else %}

            <a href="/login">دخول الإدارة</a>
            <a href="/employee-login">دخول الموظفين</a>

        {% endif %}

    </nav>

    <main>

        <h2>{{ title }}</h2>

        {{ alerts|safe }}

        {{ body|safe }}

    </main>
    """

    return render_template_string(
        template,
        title=title,
        body=body,
        alerts=alerts,
        css=CSS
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
    "/login",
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

            return redirect(
                url_for("home")
            )

        flash(
            "البريد الإلكتروني أو كلمة المرور غير صحيحة"
        )

    body = """
    <div class="form login-box">

        <form method="post">

            <input
                name="username"
                type="email"
                placeholder="البريد الإلكتروني للمدير"
                required
            >

            <input
                name="password"
                type="password"
                placeholder="كلمة المرور"
                required
            >

            <button type="submit">
                دخول الإدارة
            </button>

        </form>

    </div>
    """

    return page(
        "دخول الإدارة",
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

        <form method="post">

            <input
                name="username"
                type="email"
                placeholder="البريد الإلكتروني"
                required
            >

            <input
                name="password"
                type="password"
                placeholder="كلمة المرور"
                required
            >

            <button type="submit">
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

    session.clear()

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
# الصفحة الرئيسية
# ============================================================

@app.route("/")
def home():

    index_path = os.path.join(
        BASE_DIR,
        "index.html"
    )

    if not os.path.exists(index_path):

        return page(
            "نظام إدارة التدريب والتأهيل",
            """
            <div class="card">
                <h3>مرحباً بكم</h3>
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

        username = request.form.get(
            "username",
            ""
        ).strip()

        password = request.form.get(
            "password",
            ""
        )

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

        if not name:
            flash(
                "يرجى إدخال اسم الموظف"
            )

        elif not username:
            flash(
                "يرجى إدخال اسم المستخدم"
            )

        elif not password:
            flash(
                "يرجى إدخال كلمة المرور"
            )

        else:

            try:

                q(
                    """
                    INSERT INTO employees(
                        name,
                        department,
                        job,
                        phone,
                        username,
                        password_hash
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
                        name,
                        department,
                        job,
                        phone,
                        username,
                        generate_password_hash(
                            password
                        )
                    ),
                    commit=True
                )

                flash(
                    "تمت إضافة الموظف وحسابه بنجاح"
                )

            except Exception:

                flash(
                    "تعذر الإضافة. تأكد أن اسم المستخدم غير مكرر."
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
            <th>الاسم</th>
            <th>الإدارة</th>
            <th>المسمى</th>
            <th>اسم المستخدم</th>
        </tr>
    """

    if rows:

        for row in rows:

            table += f"""
            <tr>
                <td>{row["name"]}</td>
                <td>{row["department"] or ""}</td>
                <td>{row["job"] or ""}</td>
                <td>{row["username"] or ""}</td>
            </tr>
            """

    else:

        table += """
        <tr>
            <td colspan="4">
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

            seats = int(
                seats_value
            ) if seats_value else 0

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

            flash(
                "تمت إضافة الدورة"
            )

    rows = q(
        """
        SELECT *
        FROM courses
        ORDER BY id DESC
        """
    )

    form = """
    <div class="form">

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

            <input
                type="date"
                name="start"
            >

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
                إضافة دورة
            </button>

        </form>

    </div>
    """

    table = """
    <table>

        <tr>
            <th>الدورة</th>
            <th>المدرب</th>
            <th>البداية</th>
            <th>النهاية</th>
            <th>المكان</th>
            <th>المقاعد</th>
        </tr>
    """

    if rows:

        for row in rows:

            table += f"""
            <tr>
                <td>{row["title"]}</td>
                <td>{row["trainer"] or ""}</td>
                <td>{row["start_date"] or ""}</td>
                <td>{row["end_date"] or ""}</td>
                <td>{row["place"] or ""}</td>
                <td>{row["seats"] or 0}</td>
            </tr>
            """

    else:

        table += """
        <tr>
            <td colspan="6">
                لا توجد دورات مسجلة حالياً.
            </td>
        </tr>
        """

    table += "</table>"

    return page(
        "الدورات التدريبية",
        form + table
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
                <td>{row["employee"]}</td>
                <td>{row["course"]}</td>
                <td>{row["status"]}</td>
                <td>{row["date"]}</td>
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
                <td>{row["course"]}</td>
                <td>{row["status"]}</td>
                <td>{row["date"]}</td>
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

    body = (
        profile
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
