
import os, secrets
from datetime import datetime
from functools import wraps
from flask import Flask, request, redirect, url_for, render_template_string, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except Exception:
    psycopg2 = None

import sqlite3

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key")

DB_URL = os.environ.get("DATABASE_URL")

def conn():
    if DB_URL and psycopg2:
        c = psycopg2.connect(DB_URL)
        return c, True
    c = sqlite3.connect("training.db")
    c.row_factory = sqlite3.Row
    return c, False

def q(sql, params=(), one=False, commit=False):
    c, pg = conn()
    cur = c.cursor(cursor_factory=RealDictCursor) if pg else c.cursor()
    if pg:
        sql = sql.replace("?", "%s")
    cur.execute(sql, params)
    rows = cur.fetchone() if one else cur.fetchall()
    if commit:
        c.commit()
    cur.close(); c.close()
    return rows

def init_db():
    c, pg = conn()
    cur = c.cursor()
    if pg:
        cur.execute("""
        CREATE TABLE IF NOT EXISTS employees(
          id SERIAL PRIMARY KEY, name TEXT NOT NULL, department TEXT,
          job TEXT, phone TEXT, username TEXT UNIQUE, password_hash TEXT
        );
        CREATE TABLE IF NOT EXISTS courses(
          id SERIAL PRIMARY KEY, title TEXT NOT NULL, trainer TEXT,
          start_date TEXT, end_date TEXT, place TEXT, seats INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS messages(
          id SERIAL PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS attendance(
          id SERIAL PRIMARY KEY, employee_id INTEGER NOT NULL, course_id INTEGER NOT NULL,
          status TEXT NOT NULL, date TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS evaluations(
          id SERIAL PRIMARY KEY,
          employee_id INTEGER NOT NULL,
          course_id INTEGER NOT NULL,
          rating INTEGER NOT NULL,
          strengths TEXT,
          notes TEXT,
          created_at TEXT NOT NULL
        );
        """)
    else:
        cur.executescript("""
        CREATE TABLE IF NOT EXISTS employees(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, department TEXT,
          job TEXT, phone TEXT, username TEXT UNIQUE, password_hash TEXT
        );
        CREATE TABLE IF NOT EXISTS courses(
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, trainer TEXT,
          start_date TEXT, end_date TEXT, place TEXT, seats INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS messages(
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS attendance(
          id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER NOT NULL, course_id INTEGER NOT NULL,
          status TEXT NOT NULL, date TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS evaluations(
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          employee_id INTEGER NOT NULL,
          course_id INTEGER NOT NULL,
          rating INTEGER NOT NULL,
          strengths TEXT,
          notes TEXT,
          created_at TEXT NOT NULL
        );
        """)
    c.commit(); cur.close(); c.close()

def seed_admin():
    # Default admin can be changed after first login.
    if q("SELECT id FROM employees WHERE username=?", ("admin",), one=True):
        return
    ph = generate_password_hash(os.environ.get("ADMIN_PASSWORD", "1234"))
    c, pg = conn()
    cur = c.cursor()
    sql = "INSERT INTO employees(name,job,username,password_hash) VALUES(?,?,?,?)"
    if pg: sql = sql.replace("?", "%s")
    cur.execute(sql, ("مدير النظام", "مدير إدارة التدريب والتأهيل", "admin", ph))
    c.commit(); cur.close(); c.close()

init_db()
seed_admin()

CSS = """
<style>
body{font-family:Arial,sans-serif;background:#f4f7fa;margin:0;direction:rtl;color:#17212b}
header{background:#123b5d;color:#fff;padding:22px;text-align:center}
nav{background:#fff;padding:12px;text-align:center;box-shadow:0 2px 8px #ddd;position:sticky;top:0;z-index:3}
nav a{color:#123b5d;text-decoration:none;font-weight:bold;margin:0 7px}
main{max-width:1100px;margin:24px auto;padding:0 14px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:15px}
.card,.form{background:#fff;padding:20px;border-radius:12px;box-shadow:0 2px 10px #dfe5ea;margin-bottom:16px}
.big{font-size:30px;font-weight:bold;color:#123b5d}
input,textarea,select{width:100%;padding:11px;margin:6px 0 13px;box-sizing:border-box;border:1px solid #ccd5dd;border-radius:7px}
button,.btn{background:#123b5d;color:#fff;border:0;border-radius:7px;padding:11px 17px;cursor:pointer;text-decoration:none;display:inline-block}
table{width:100%;border-collapse:collapse;background:#fff}
th,td{padding:11px;border-bottom:1px solid #e1e5e8;text-align:right}
th{background:#eaf0f5}
.alert{background:#fff2cc;padding:12px;border-radius:8px;margin-bottom:12px}
@media(max-width:650px){nav a{display:inline-block;margin:5px 3px;font-size:13px}th,td{font-size:13px}}
</style>
"""

def page(title, body):
    alerts = "".join(f"<div class='alert'>{m}</div>" for m in session.pop("_flashes", []))
    return render_template_string(CSS + """
<header><h1>نظام إدارة التدريب والتأهيل</h1><div>وزارة التعليم العالي والبحث العلمي</div></header>
<nav>
{% if session.get('role')=='admin' %}
<a href="/">الرئيسية</a><a href="/employees">الموظفون</a><a href="/courses">الدورات</a>
<a href="/attendance">الحضور</a><a href="/evaluations">تقييم الموظفين</a><a href="/messages">التعاميم</a><a href="/logout">خروج</a>
{% elif session.get('role')=='employee' %}
<a href="/employee">بوابتي</a><a href="/logout">خروج</a>
{% else %}
<a href="/login">دخول الإدارة</a><a href="/employee-login">دخول الموظفين</a>
{% endif %}
</nav><main><h2>{{title}}</h2>{{alerts|safe}}{{body|safe}}</main>
""", title=title, body=body, alerts=alerts)

def admin_required(fn):
    @wraps(fn)
    def wrap(*a, **kw):
        if session.get("role") != "admin": return redirect(url_for("login"))
        return fn(*a, **kw)
    return wrap

def emp_required(fn):
    @wraps(fn)
    def wrap(*a, **kw):
        if session.get("role") != "employee": return redirect(url_for("employee_login"))
        return fn(*a, **kw)
    return wrap

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        u=request.form.get("username","").strip()
        p=request.form.get("password","")
        row=q("SELECT * FROM employees WHERE username=?", (u,), one=True)
        if row and u=="admin" and check_password_hash(row["password_hash"],p):
            session.clear(); session["role"]="admin"; session["employee_id"]=row["id"]
            return redirect(url_for("home"))
        flash("بيانات الدخول غير صحيحة")
    return page("دخول الإدارة", """<div class='form' style='max-width:430px;margin:auto'>
    <form method='post'><input name='username' placeholder='اسم المستخدم' required>
    <input name='password' type='password' placeholder='كلمة المرور' required>
    <button>دخول</button></form></div>""")

@app.route("/employee-login", methods=["GET","POST"])
def employee_login():
    if request.method=="POST":
        u=request.form.get("username","").strip()
        p=request.form.get("password","")
        row=q("SELECT * FROM employees WHERE username=?", (u,), one=True)
        if row and u!="admin" and row["password_hash"] and check_password_hash(row["password_hash"],p):
            session.clear(); session["role"]="employee"; session["employee_id"]=row["id"]
            return redirect(url_for("employee_portal"))
        flash("بيانات الدخول غير صحيحة")
    return page("دخول الموظفين", """<div class='form' style='max-width:430px;margin:auto'>
    <form method='post'><input name='username' placeholder='اسم المستخدم' required>
    <input name='password' type='password' placeholder='كلمة المرور' required>
    <button>دخول الموظف</button></form></div>""")

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.route("/")
@admin_required
def home():
    e=q("SELECT COUNT(*) n FROM employees WHERE username<>'admin'",one=True)["n"]
    c=q("SELECT COUNT(*) n FROM courses",one=True)["n"]
    m=q("SELECT COUNT(*) n FROM messages",one=True)["n"]
    return page("لوحة التحكم",f"""<div class='grid'>
    <div class='card'>الموظفون<div class='big'>{e}</div></div>
    <div class='card'>الدورات<div class='big'>{c}</div></div>
    <div class='card'>التعاميم<div class='big'>{m}</div></div>
    </div><div class='card'><h3>مرحباً بك</h3>
    <p>من هنا تدير التدريب والتأهيل والتواصل والحضور.</p></div>""")

@app.route("/employees",methods=["GET","POST"])
@admin_required
def employees():
    if request.method=="POST":
        name=request.form["name"].strip()
        user=request.form["username"].strip()
        pwd=request.form["password"]
        try:
            q("""INSERT INTO employees(name,department,job,phone,username,password_hash)
                 VALUES(?,?,?,?,?,?)""",
              (name,request.form["department"],request.form["job"],request.form["phone"],
               user,generate_password_hash(pwd)),commit=True)
            flash("تمت إضافة الموظف وحسابه بنجاح")
        except Exception:
            flash("تعذر الإضافة. تأكد أن اسم المستخدم غير مكرر.")
    rows=q("SELECT * FROM employees WHERE username<>'admin' ORDER BY id DESC")
    form="""<div class='form'><form method='post'>
    <input name='name' placeholder='اسم الموظف' required>
    <input name='department' placeholder='الإدارة / القطاع'>
    <input name='job' placeholder='المسمى الوظيفي'>
    <input name='phone' placeholder='رقم الهاتف'>
    <input name='username' placeholder='اسم المستخدم' required>
    <input name='password' placeholder='كلمة المرور' required>
    <button>إضافة الموظف وإنشاء الحساب</button></form></div>"""
    t="<table><tr><th>الاسم</th><th>الإدارة</th><th>المسمى</th><th>اسم المستخدم</th></tr>"
    for r in rows:t+=f"<tr><td>{r['name']}</td><td>{r['department'] or ''}</td><td>{r['job'] or ''}</td><td>{r['username']}</td></tr>"
    return page("الموظفون",form+t+"</table>")

@app.route("/courses",methods=["GET","POST"])
@admin_required
def courses():
    if request.method=="POST":
        q("""INSERT INTO courses(title,trainer,start_date,end_date,place,seats)
             VALUES(?,?,?,?,?,?)""",(request.form["title"],request.form["trainer"],request.form["start"],
             request.form["end"],request.form["place"],request.form["seats"] or 0),commit=True)
        flash("تمت إضافة الدورة")
    rows=q("SELECT * FROM courses ORDER BY id DESC")
    form="""<div class='form'><form method='post'>
    <input name='title' placeholder='اسم الدورة' required><input name='trainer' placeholder='المدرب'>
    <input type='date' name='start'><input type='date' name='end'>
    <input name='place' placeholder='مكان التدريب'><input type='number' name='seats' placeholder='عدد المقاعد'>
    <button>إضافة دورة</button></form></div>"""
    t="<table><tr><th>الدورة</th><th>المدرب</th><th>البداية</th><th>النهاية</th><th>المكان</th></tr>"
    for r in rows:t+=f"<tr><td>{r['title']}</td><td>{r['trainer'] or ''}</td><td>{r['start_date'] or ''}</td><td>{r['end_date'] or ''}</td><td>{r['place'] or ''}</td></tr>"
    return page("الدورات التدريبية",form+t+"</table>")

@app.route("/attendance",methods=["GET","POST"])
@admin_required
def attendance():
    if request.method=="POST":
        q("INSERT INTO attendance(employee_id,course_id,status,date) VALUES(?,?,?,?,?)",
          (request.form["employee_id"],request.form["course_id"],request.form["status"],
           datetime.now().strftime("%Y-%m-%d")),commit=True)
        flash("تم تسجيل الحضور")
    emps=q("SELECT id,name FROM employees WHERE username<>'admin' ORDER BY name")
    courses=q("SELECT id,title FROM courses ORDER BY title")
    rows=q("""SELECT a.*,e.name employee,c.title course FROM attendance a
              JOIN employees e ON e.id=a.employee_id JOIN courses c ON c.id=a.course_id ORDER BY a.id DESC""")
    opts_e="".join(f"<option value='{e['id']}'>{e['name']}</option>" for e in emps)
    opts_c="".join(f"<option value='{c['id']}'>{c['title']}</option>" for c in courses)
    form=f"""<div class='form'><form method='post'><select name='employee_id' required><option value=''>اختر الموظف</option>{opts_e}</select>
    <select name='course_id' required><option value=''>اختر الدورة</option>{opts_c}</select>
    <select name='status'><option>حاضر</option><option>غائب</option></select><button>تسجيل</button></form></div>"""
    t="<table><tr><th>الموظف</th><th>الدورة</th><th>الحالة</th><th>التاريخ</th></tr>"
    for r in rows:t+=f"<tr><td>{r['employee']}</td><td>{r['course']}</td><td>{r['status']}</td><td>{r['date']}</td></tr>"
    return page("الحضور والغياب",form+t+"</table>")

@app.route("/evaluations",methods=["GET","POST"])
@admin_required
def evaluations():
    if request.method=="POST":
        employee_id=request.form["employee_id"]
        course_id=request.form["course_id"]
        rating=request.form["rating"]
        strengths=request.form.get("strengths","").strip()
        notes=request.form.get("notes","").strip()
        q("""INSERT INTO evaluations(employee_id,course_id,rating,strengths,notes,created_at)
             VALUES(?,?,?,?,?,?)""",
          (employee_id,course_id,rating,strengths,notes,
           datetime.now().strftime("%Y-%m-%d %H:%M")),commit=True)
        flash("تم حفظ تقييم الموظف بنجاح")

    emps=q("SELECT id,name FROM employees WHERE username<>'admin' ORDER BY name")
    courses=q("SELECT id,title FROM courses ORDER BY title")
    rows=q("""SELECT v.*,e.name employee,c.title course
              FROM evaluations v
              JOIN employees e ON e.id=v.employee_id
              JOIN courses c ON c.id=v.course_id
              ORDER BY v.id DESC""")

    opts_e="".join(f"<option value='{e['id']}'>{e['name']}</option>" for e in emps)
    opts_c="".join(f"<option value='{c['id']}'>{c['title']}</option>" for c in courses)

    form=f"""<div class='form'><form method='post'>
    <select name='employee_id' required>
      <option value=''>اختر الموظف</option>{opts_e}
    </select>
    <select name='course_id' required>
      <option value=''>اختر الدورة</option>{opts_c}
    </select>
    <select name='rating' required>
      <option value=''>التقييم العام</option>
      <option value='1'>1 - ضعيف</option>
      <option value='2'>2 - مقبول</option>
      <option value='3'>3 - جيد</option>
      <option value='4'>4 - جيد جداً</option>
      <option value='5'>5 - ممتاز</option>
    </select>
    <textarea name='strengths' rows='4' placeholder='نقاط القوة / مستوى الاستفادة'></textarea>
    <textarea name='notes' rows='4' placeholder='ملاحظات وتوصيات'></textarea>
    <button>حفظ تقييم الموظف</button></form></div>"""

    t="<table><tr><th>الموظف</th><th>اسم الدورة</th><th>التقييم</th><th>نقاط القوة / الاستفادة</th><th>الملاحظات</th><th>التاريخ</th></tr>"
    for r in rows:
        t+=f"<tr><td>{r['employee']}</td><td>{r['course']}</td><td>{r['rating']}/5</td><td>{r['strengths'] or ''}</td><td>{r['notes'] or ''}</td><td>{r['created_at']}</td></tr>"
    t+="</table>"
    return page("تقييم الموظفين",form+t)

@app.route("/messages",methods=["GET","POST"])
@admin_required
def messages():
    if request.method=="POST":
        q("INSERT INTO messages(title,body,created_at) VALUES(?,?,?)",
          (request.form["title"],request.form["body"],datetime.now().strftime("%Y-%m-%d %H:%M")),commit=True)
        flash("تم نشر التعميم")
    rows=q("SELECT * FROM messages ORDER BY id DESC")
    form="""<div class='form'><form method='post'><input name='title' placeholder='عنوان التعميم' required>
    <textarea name='body' rows='5' placeholder='نص التعميم' required></textarea><button>نشر</button></form></div>"""
    items="".join(f"<div class='card'><h3>{r['title']}</h3><p>{r['body']}</p><small>{r['created_at']}</small></div>" for r in rows)
    return page("التعاميم والتواصل",form+items)

@app.route("/employee")
@emp_required
def employee_portal():
    eid=session["employee_id"]
    e=q("SELECT * FROM employees WHERE id=?", (eid,), one=True)
    att=q("""SELECT a.*,c.title course FROM attendance a JOIN courses c ON c.id=a.course_id
             WHERE a.employee_id=? ORDER BY a.id DESC""",(eid,))
    msgs=q("SELECT * FROM messages ORDER BY id DESC")
    evaluations=q("""SELECT v.*,c.title course FROM evaluations v
                     JOIN courses c ON c.id=v.course_id
                     WHERE v.employee_id=? ORDER BY v.id DESC""",(eid,))
    t="<table><tr><th>الدورة</th><th>الحالة</th><th>التاريخ</th></tr>"
    for r in att:t+=f"<tr><td>{r['course']}</td><td>{r['status']}</td><td>{r['date']}</td></tr>"
    t+="</table>"
    et="<table><tr><th>الدورة</th><th>التقييم</th><th>نقاط القوة / الاستفادة</th><th>الملاحظات</th><th>التاريخ</th></tr>"
    for r in evaluations:
        et+=f"<tr><td>{r['course']}</td><td>{r['rating']}/5</td><td>{r['strengths'] or ''}</td><td>{r['notes'] or ''}</td><td>{r['created_at']}</td></tr>"
    et+="</table>"
    m="".join(f"<div class='card'><h3>{x['title']}</h3><p>{x['body']}</p><small>{x['created_at']}</small></div>" for x in msgs)
    return page("بوابة الموظف",f"<div class='card'><h3>مرحباً {e['name']}</h3><p>{e['department'] or ''} - {e['job'] or ''}</p></div><h3>الحضور</h3>{t}<h3>تقييماتي</h3>{et}<h3>التعاميم</h3>{m}")

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT","5000")))
