import os, secrets, json
from datetime import timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, abort
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from flask_wtf.csrf import CSRFProtect
from models import connect, init_db

app = Flask(__name__)
production = os.environ.get("NEMAHAI_ENV", "development").lower() == "production"
secret_key = os.environ.get("SECRET_KEY")
if production and not secret_key:
    raise RuntimeError("SECRET_KEY must be configured before production startup.")
app.secret_key = secret_key or secrets.token_hex(32)
app.config.update(
    SECRET_KEY=app.secret_key,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=production,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)
csrf = CSRFProtect(app)

def setting(key, default=""):
    with connect() as db:
        row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default

def audit(action, target="", details="", db=None):
    values=(session.get("user_id"), session.get("username","system"), session.get("role","system"), action, target, str(details), request.remote_addr)
    if db is not None:
        db.execute("INSERT INTO audit_logs(user_id,username,role,action,target,details,ip) VALUES(?,?,?,?,?,?,?)", values)
    else:
        with connect() as audit_db:
            audit_db.execute("INSERT INTO audit_logs(user_id,username,role,action,target,details,ip) VALUES(?,?,?,?,?,?,?)", values)

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"): return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped

def assigned_role_names(user_id, db=None):
    if db is not None:
        rows = db.execute(
            "SELECT r.name,r.code FROM user_roles ur JOIN roles r ON r.id=ur.role_id WHERE ur.user_id=?",
            (user_id,)
        ).fetchall()
        return {value for row in rows for value in (row["name"], row["code"])}
    with connect() as conn:
        return assigned_role_names(user_id, conn)

def roles(*allowed):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user_id = session.get("user_id")
            if not user_id: return redirect(url_for("login"))
            if not (assigned_role_names(user_id) & set(allowed)): abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return decorate

def permissions_required(*required):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user_id = session.get("user_id")
            if not user_id: return redirect(url_for("login"))
            placeholders = ",".join("?" for _ in required)
            with connect() as db:
                rows = db.execute(
                    f"""SELECT DISTINCT p.code FROM user_roles ur
                        JOIN role_permissions rp ON rp.role_id=ur.role_id
                        JOIN permissions p ON p.id=rp.permission_id
                        WHERE ur.user_id=? AND p.code IN ({placeholders})""",
                    (user_id, *required)
                ).fetchall()
            granted = {row["code"] for row in rows}
            if not set(required).issubset(granted): abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return decorate

def seed():
    init_db()
    with connect() as db:
        if not db.execute("SELECT 1 FROM users LIMIT 1").fetchone() and (app.config.get("TESTING") or os.environ.get("NEMAHAI_ENABLE_DEMO_DATA") == "1"):
            db.execute("INSERT INTO students(student_id,first_name,last_name,programme) VALUES('NEM/2026/001','Amina','Mashauri','Diploma in Nursing')")
            sid=db.execute("SELECT id FROM students WHERE student_id='NEM/2026/001'").fetchone()["id"]
            for username, role in [("student1","Student"),("finance1","Finance"),("academic1","Academic"),("hod1","HOD"),("dev1","Developer")]:
                db.execute("INSERT INTO users(username,password_hash,role,student_id) VALUES(?,?,?,?)",
                           (username,generate_password_hash("123456"),role,sid if role=="Student" else None))
        # Synchronize demo and legacy accounts created after init_db().
        for user in db.execute("SELECT id,role FROM users").fetchall():
            role = db.execute("SELECT id FROM roles WHERE name=? OR code=?", (user["role"], user["role"])).fetchone()
            if role:
                db.execute("INSERT OR IGNORE INTO user_roles(user_id,role_id) VALUES(?,?)", (user["id"], role["id"]))

        bootstrap_password=os.environ.get("NEMAHAI_SUPERADMIN_PASSWORD")
        if bootstrap_password and len(bootstrap_password) >= 14 and not db.execute("SELECT 1 FROM users WHERE role='Super Admin' LIMIT 1").fetchone():
            db.execute("INSERT OR IGNORE INTO users(username,password_hash,role) VALUES(?,?,?)",
                       ("superadmin",generate_password_hash(bootstrap_password),"Super Admin"))
            user=db.execute("SELECT id FROM users WHERE username='superadmin'").fetchone()
            role=db.execute("SELECT id FROM roles WHERE code='SUPER_ADMIN'").fetchone()
            if user and role: db.execute("INSERT OR IGNORE INTO user_roles(user_id,role_id) VALUES(?,?)",(user["id"],role["id"]))

@app.context_processor
def common():
    return {"active_year":setting("academic_year"),"active_semester":setting("active_semester"),
            "money":lambda n:f"TZS {int(n or 0):,}"}

@app.route("/")
def home(): return redirect(url_for("dashboard") if session.get("user_id") else url_for("login"))

@app.route("/login",methods=["GET","POST"])
def login():
    if request.method=="POST":
        with connect() as db: user=db.execute("SELECT * FROM users WHERE username=? AND active=1",(request.form.get("username",""),)).fetchone()
        if user and check_password_hash(user["password_hash"],request.form.get("password","")):
            role_names = assigned_role_names(user["id"])
            if not role_names:
                flash("Akaunti haina role iliyoidhinishwa. Wasiliana na ICT.", "error")
                return render_template("login.html"), 403
            session.clear(); session.permanent=True
            session.update(user_id=user["id"],username=user["username"],role=user["role"],roles=sorted(role_names),student_pk=user["student_id"],department_id=user["department_id"],staff_id=user["staff_id"])
            audit("LOGIN"); return redirect(url_for("dashboard"))
        flash("Username au password si sahihi","error")
    return render_template("login.html")

@app.route("/logout",methods=["POST"])
@login_required
def logout():
    audit("LOGOUT"); session.clear(); return redirect(url_for("login"))

def eligibility(db, sid):
    year=setting("academic_year"); sem=int(setting("active_semester","1")); limit=int(setting("school_fee","150000"))
    paid=db.execute("SELECT COALESCE(SUM(p.amount),0) n FROM payments p JOIN invoices i ON i.id=p.invoice_id WHERE i.student_id=? AND i.academic_year=? AND i.semester=? AND i.cancelled=0",(sid,year,sem)).fetchone()["n"]
    debt=db.execute("SELECT COALESCE(SUM(amount-paid),0) n FROM invoices WHERE student_id=? AND cancelled=0",(sid,)).fetchone()["n"]
    return {"eligible":paid>=limit and debt==0,"paid":paid,"limit":limit,"debt":debt,"year":year,"semester":sem}

@app.route("/dashboard")
@login_required
def dashboard():
    with connect() as db:
        if session["role"]=="Student":
            student=db.execute("SELECT * FROM students WHERE id=?",(session["student_pk"],)).fetchone()
            invoices=db.execute("SELECT * FROM invoices WHERE student_id=? ORDER BY id DESC",(student["id"],)).fetchall()
            paid=db.execute("SELECT COALESCE(SUM(p.amount),0) n FROM payments p JOIN invoices i ON i.id=p.invoice_id WHERE i.student_id=?",(student["id"],)).fetchone()["n"]
            balance=db.execute("SELECT COALESCE(SUM(amount-paid),0) n FROM invoices WHERE student_id=? AND cancelled=0",(student["id"],)).fetchone()["n"]
            return render_template("dashboard.html",student=student,invoices=invoices,paid=paid,balance=balance,exam=eligibility(db,student["id"]))
        stats={k:db.execute(q).fetchone()["n"] for k,q in {"students":"SELECT COUNT(*) n FROM students","invoices":"SELECT COUNT(*) n FROM invoices","paid":"SELECT COALESCE(SUM(amount),0) n FROM payments WHERE date(paid_at)=date('now')","debt":"SELECT COALESCE(SUM(amount-paid),0) n FROM invoices WHERE cancelled=0"}.items()}
    return render_template("dashboard.html",stats=stats,role=session["role"])

@app.route("/payments")
@login_required
def payments():
    with connect() as db:
        if session["role"]=="Student": invoices=db.execute("SELECT * FROM invoices WHERE student_id=? ORDER BY id DESC",(session["student_pk"],)).fetchall()
        elif session["role"] in ("Finance","HOD","Developer"): invoices=db.execute("SELECT i.*,s.student_id sid,s.first_name,s.last_name FROM invoices i JOIN students s ON s.id=i.student_id ORDER BY i.id DESC").fetchall()
        else: abort(403)
    return render_template("payments.html",invoices=invoices)

@app.route("/invoices/new",methods=["GET","POST"])
@login_required
def create_invoice():
    if session["role"] not in ("Student","Finance"): abort(403)
    with connect() as db:
        students=db.execute("SELECT * FROM students ORDER BY student_id").fetchall()
        if request.method=="POST":
            sid=session["student_pk"] if session["role"]=="Student" else int(request.form["student_id"])
            student=db.execute("SELECT * FROM students WHERE id=?",(sid,)).fetchone()
            fee=request.form.get("fee_type","School Fee"); sem=int(setting("active_semester","1"))
            if fee=="School Fee": amount=int(setting("school_fee","150000")); mode="EXACT"
            elif fee=="Tuition": amount=int(int(setting("annual_tuition","1000000"))*{1:.5,2:.3,3:.2}[sem]); mode="PARTIAL"
            else: amount=int(request.form.get("amount",0)); mode="EXACT" if fee in ("Carry Fee","Retake Fee","Repeater Fee") else "PARTIAL"
            if amount<=0: flash("Weka kiasi halali","error"); return render_template("create_invoice.html",students=students)
            invoice=f"INV-{__import__('datetime').datetime.now().year}-{secrets.randbelow(900000)+100000}"
            control=f"99436{secrets.randbelow(10**7):07d}"
            db.execute("INSERT INTO invoices(invoice_no,control_number,student_id,academic_year,semester,description,fee_type,payment_mode,amount,created_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (invoice,control,sid,setting("academic_year"),sem,fee,fee,mode,amount,session["user_id"]))
            audit("CREATE_INVOICE",student["student_id"],invoice,db=db); flash(f"Invoice {invoice}; Control Number {control}","success")
            return redirect(url_for("payments"))
    return render_template("create_invoice.html",students=students)

def sandbox_payment(payload):
    if setting("nmb_mode","sandbox")!="sandbox": return jsonify(ok=False,error="Live NMB signature verification is not configured."),401
    control=str(payload.get("control_number","")); amount=int(payload.get("amount",0) or 0); tx=str(payload.get("transaction_ref") or secrets.token_hex(12))
    with connect() as db:
        invoice=db.execute("SELECT * FROM invoices WHERE control_number=? AND cancelled=0",(control,)).fetchone()
        if not invoice: return jsonify(ok=False,error="Unknown control number"),404
        if db.execute("SELECT 1 FROM payments WHERE transaction_ref=?",(tx,)).fetchone(): return jsonify(ok=False,error="Duplicate transaction"),409
        due=invoice["amount"]-invoice["paid"]
        if amount<=0 or amount>due or (invoice["payment_mode"]=="EXACT" and amount!=due): return jsonify(ok=False,error="Invalid amount or EXACT invoice"),400
        db.execute("INSERT INTO payments(transaction_ref,invoice_id,control_number,amount,payer,method,paid_at,verified_by,raw_payload) VALUES(?,?,?,?,?,?,?,?,?)",
                   (tx,invoice["id"],control,amount,payload.get("payer",""),payload.get("method","NMB Sandbox"),payload.get("paid_at") or __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),"SANDBOX",json.dumps(payload)))
        paid=invoice["paid"]+amount; db.execute("UPDATE invoices SET paid=?,status=? WHERE id=?",(paid,"Paid" if paid==invoice["amount"] else "Partially Paid",invoice["id"]))
        balance=db.execute("SELECT COALESCE(SUM(amount-paid),0) n FROM invoices WHERE student_id=? AND cancelled=0",(invoice["student_id"],)).fetchone()["n"]
        pid=db.execute("SELECT id FROM payments WHERE transaction_ref=?",(tx,)).fetchone()["id"]
        receipt=f"RCT-{__import__('datetime').datetime.now().year}-{secrets.randbelow(900000)+100000}"
        db.execute("INSERT INTO receipts(receipt_no,payment_id,balance_after) VALUES(?,?,?)",(receipt,pid,balance)); audit("SANDBOX_PAYMENT",control,receipt,db=db)
        return jsonify(ok=True,receipt_no=receipt,paid=paid,balance=invoice["amount"]-paid,student_balance=balance)

@app.route("/api/nmb/callback",methods=["POST"])
@csrf.exempt
def nmb_callback():
    expected=os.environ.get("NMB_SANDBOX_TOKEN","")
    supplied=request.headers.get("X-Sandbox-Token","")
    if not expected or not secrets.compare_digest(expected,supplied):
        return jsonify(ok=False,error="Sandbox callback authentication failed. Configure NMB_SANDBOX_TOKEN."),401
    return sandbox_payment(request.get_json(silent=True) or request.form.to_dict())

@app.route("/sandbox/pay/<int:invoice_id>",methods=["POST"])
@roles("Student","Finance","Developer")
def sandbox_pay(invoice_id):
    with connect() as db:
        invoice=db.execute("SELECT * FROM invoices WHERE id=?",(invoice_id,)).fetchone()
        if not invoice: abort(404)
        if session["role"]=="Student" and invoice["student_id"]!=session["student_pk"]: abort(403)
        amount=int(request.form.get("amount",invoice["amount"]-invoice["paid"]))
    result=sandbox_payment({"control_number":invoice["control_number"],"amount":amount,"transaction_ref":"SBX-"+secrets.token_hex(8),"payer":session["username"]})
    response=result[0] if isinstance(result,tuple) else result
    payload=response.get_json(silent=True) or {}
    ok=bool(payload.get("ok"))
    flash("Sandbox payment completed" if ok else payload.get("error","Sandbox payment failed"),"success" if ok else "error")
    return redirect(url_for("payments"))

@app.route("/exam-slip")
@roles("Student")
def exam_slip():
    with connect() as db:
        student=db.execute("SELECT * FROM students WHERE id=?",(session["student_pk"],)).fetchone(); e=eligibility(db,student["id"])
        if not e["eligible"]: flash("Hujalipa ada au una deni. Nenda kwa Finance.","error"); return redirect(url_for("dashboard"))
        exam=db.execute("SELECT * FROM exam_numbers WHERE student_id=? AND academic_year=? AND semester=?",(student["id"],e["year"],e["semester"])).fetchone()
        if not exam:
            number=f"NEM-EX-{__import__('datetime').datetime.now().year}-{secrets.randbelow(900000)+100000}"
            db.execute("INSERT INTO exam_numbers(student_id,academic_year,semester,exam_number,issued_by) VALUES(?,?,?,?,?)",(student["id"],e["year"],e["semester"],number,session["user_id"]))
            exam=db.execute("SELECT * FROM exam_numbers WHERE student_id=? AND academic_year=? AND semester=?",(student["id"],e["year"],e["semester"])).fetchone(); audit("ISSUE_EXAM_NUMBER",student["student_id"],number,db=db)
    return render_template("exam_slip.html",student=student,exam=exam,eligibility=e)

@app.route("/settings/integrations",methods=["GET","POST"])
@roles("Developer")
@permissions_required("system.configure")
def settings():
    keys=["nmb_mode","nmb_merchant_id","nmb_api_key","nmb_api_secret","nmb_account_number","nmb_callback_url","academic_year","active_semester","school_fee","annual_tuition"]
    if request.method=="POST":
        with connect() as db:
            for key in keys:
                value=request.form.get(key)
                if value: db.execute("INSERT INTO settings(key,value,updated_by) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_by=excluded.updated_by",(key,value,session["user_id"]))
            audit("UPDATE_SETTINGS","integrations",db=db)
        flash("Settings saved","success"); return redirect(url_for("settings"))
    return render_template("settings_integrations.html",vals={k:setting(k) for k in keys})

@app.route("/settings/test-nmb",methods=["POST"])
@roles("Developer")
@permissions_required("system.configure")
def test_nmb():
    if setting("nmb_mode","sandbox")=="sandbox": return jsonify(ok=True,status="Sandbox ready",message="Local simulator only; no live NMB connection verified.")
    return jsonify(ok=False,message="Official NMB API contract and credentials required."),400

@app.route("/admin/students",methods=["GET","POST"])
@roles("Super Admin","System Administrator","Admissions / Registrar","Finance","Academic","HOD","Developer")
@permissions_required("students.manage")
def students():
    catalog_routes.ensure_catalog_schema()
    with connect() as db:
        active_courses=db.execute("""
            SELECT c.id,c.code,c.name,f.id fee_structure_id,f.annual_fee
            FROM courses c JOIN course_fee_structures f ON f.course_id=c.id
            WHERE c.status='Active' AND f.status='Active' AND f.academic_year=?
            ORDER BY c.name
        """,(setting("academic_year"),)).fetchall()
        if request.method=="POST":
            f=request.form
            duplicate=db.execute("SELECT * FROM students WHERE lower(first_name)=lower(?) AND lower(last_name)=lower(?) AND dob=? AND phone=?",(f["first_name"],f["last_name"],f.get("dob"),f.get("phone"))).fetchone()
            course=next((c for c in active_courses if str(c["id"])==f.get("course_id")),None)
            if duplicate:
                flash("Possible duplicate: "+duplicate["student_id"],"error")
            elif not course:
                flash("Chagua course yenye fee structure Active kwa academic year hii kabla ya admission.","error")
            else:
                year=__import__('datetime').datetime.now().year
                prefix=setting("student_id_prefix","NEM").strip().upper() or "NEM"
                pattern=f"{prefix}/{year}/{course['code']}/%"
                n=db.execute("SELECT COUNT(*) n FROM students WHERE student_id LIKE ?",(pattern,)).fetchone()["n"]+1
                sid=f"{prefix}/{year}/{course['code']}/{n:03d}"
                db.execute("""INSERT INTO students(
                    student_id,first_name,middle_name,last_name,dob,phone,email,programme,
                    study_year,semester,category,gender,address,guardian,admission_date,
                    course_id,fee_structure_id
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (sid,f["first_name"],f.get("middle_name"),f["last_name"],f.get("dob"),f.get("phone"),
                 f.get("email"),course["name"],int(f.get("study_year",1)),int(f.get("semester",1)),
                 f.get("category","Private"),f.get("gender"),f.get("address"),f.get("guardian"),
                 f.get("admission_date"),course["id"],course["fee_structure_id"]))
                audit("REGISTER_STUDENT",sid,f"course={course['code']}; fee_structure_id={course['fee_structure_id']}",db=db)
                flash("Registered "+sid,"success")
        rows=db.execute("""SELECT s.*,c.code course_code,c.name course_name,f.annual_fee
                           FROM students s LEFT JOIN courses c ON c.id=s.course_id
                           LEFT JOIN course_fee_structures f ON f.id=s.fee_structure_id
                           ORDER BY s.id DESC""").fetchall()
    return render_template("profile.html",student=None,students=rows,courses=active_courses)

@app.route("/requests",methods=["GET","POST"])
@login_required
def requests_page():
    if session["role"] not in ("Student","HOD","Developer"): abort(403)
    with connect() as db:
        if request.method=="POST" and session["role"]=="Student":
            db.execute("INSERT INTO requests(student_id,request_type,details) VALUES(?,?,?)",(session["student_pk"],request.form["request_type"],request.form.get("details",""))); audit("SUBMIT_REQUEST",request.form["request_type"],db=db)
        rows=db.execute("SELECT * FROM requests WHERE student_id=? ORDER BY id DESC",(session["student_pk"],)).fetchall() if session["role"]=="Student" else db.execute("SELECT * FROM requests ORDER BY id DESC").fetchall()
    return render_template("requests.html",rows=rows)

@app.route("/audit")
@roles("HOD","Developer")
@permissions_required("audit.view")
def audit_page():
    with connect() as db: rows=db.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 500").fetchall()
    return render_template("reports.html",rows=rows,audit=True)

@app.route("/reports")
@roles("Finance","HOD","Developer")
@permissions_required("reports.view")
def reports():
    with connect() as db: rows=db.execute("SELECT s.student_id,s.first_name,s.last_name,s.programme,COALESCE(SUM(i.amount),0) invoiced,COALESCE(SUM(i.paid),0) paid,COALESCE(SUM(i.amount-i.paid),0) balance FROM students s LEFT JOIN invoices i ON i.student_id=s.id AND i.cancelled=0 GROUP BY s.id").fetchall()
    return render_template("reports.html",rows=rows)

@app.route("/profile")
@login_required
def profile():
    with connect() as db: student=db.execute("SELECT * FROM students WHERE id=?",(session["student_pk"],)).fetchone() if session["role"]=="Student" else None
    return render_template("profile.html",student=student)


# ---------- Institutional identity, departments and staff ----------
SAFE_STAFF_ROLES = [
    "Administration Officer", "Department HOD", "Admissions / Registrar",
    "Finance Accountant", "Academic Officer", "Examination Officer", "Lecturer",
    "HR Officer", "Procurement Officer", "Stores Officer", "Library Officer",
    "Student Welfare Officer", "ICT Officer", "Quality Assurance Officer"
]

def link_user_role(db, user_id, role_name):
    role = db.execute("SELECT id FROM roles WHERE name=? OR code=?", (role_name, role_name)).fetchone()
    if role:
        db.execute("INSERT OR IGNORE INTO user_roles(user_id,role_id) VALUES(?,?)", (user_id, role["id"]))

@app.route("/admin/users", methods=["GET", "POST"])
@roles("Super Admin", "Institution Owner", "System Administrator")
@permissions_required("users.manage")
def user_management():
    actor = session["role"]
    with connect() as db:
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            role_name = request.form.get("role", "").strip()
            department_id = request.form.get("department_id") or None
            staff_id = request.form.get("staff_id") or None
            student_id = request.form.get("student_id") or None
            allowed = SAFE_STAFF_ROLES + ["Student"]
            if actor == "Super Admin":
                allowed += ["Institution Owner", "System Administrator"]
            elif actor == "Institution Owner":
                allowed += ["System Administrator"]
            if not username or len(password) < 10 or role_name not in allowed or (role_name == "Student" and not student_id):
                flash("Username, role halali, password ya herufi 10+ na Student ID kwa student account vinahitajika.", "error")
            else:
                try:
                    cur = db.execute("INSERT INTO users(username,password_hash,role,department_id,staff_id,student_id) VALUES(?,?,?,?,?,?)",
                                     (username, generate_password_hash(password), role_name, department_id, staff_id, student_id if role_name == "Student" else None))
                    link_user_role(db, cur.lastrowid, role_name)
                    audit("CREATE_USER", username, f"role={role_name}; department_id={department_id}",db=db)
                    flash("User account created successfully.", "success")
                except Exception:
                    flash("Account haikuundwa. Hakikisha username haijatumika na department/staff ni sahihi.", "error")
        users = db.execute("""SELECT u.id,u.username,u.role,u.active,d.name department,
                              s.staff_no,s.first_name,s.last_name
                              FROM users u LEFT JOIN departments d ON d.id=u.department_id
                              LEFT JOIN staff_profiles s ON s.id=u.staff_id ORDER BY u.id DESC""").fetchall()
        departments = db.execute("SELECT id,code,name,status FROM departments ORDER BY name").fetchall()
        staff = db.execute("SELECT id,staff_no,first_name,last_name FROM staff_profiles ORDER BY last_name").fetchall()
        students = db.execute("SELECT id,student_id,first_name,last_name FROM students ORDER BY student_id").fetchall()
    return render_template("admin_users.html", users=users, departments=departments, staff=staff, students=students, staff_roles=SAFE_STAFF_ROLES)

@app.route("/admin/departments", methods=["GET", "POST"])
@roles("Super Admin", "System Administrator")
@permissions_required("departments.manage")
def department_management():
    with connect() as db:
        if request.method == "POST":
            code = request.form.get("code", "").strip().upper()
            name = request.form.get("name", "").strip()
            if not code or not name:
                flash("Department code na name zinahitajika.", "error")
            else:
                try:
                    db.execute("INSERT INTO departments(code,name,description,status) VALUES(?,?,?,'Proposed')",
                               (code, name, request.form.get("description", "").strip()))
                    audit("CREATE_DEPARTMENT", code, name,db=db)
                    flash("Department added as Proposed. Confirm it with NEMAHAI before activating.", "success")
                except Exception:
                    flash("Department code tayari ipo au taarifa si sahihi.", "error")
        rows = db.execute("SELECT * FROM departments ORDER BY name").fetchall()
    return render_template("admin_departments.html", departments=rows)

@app.route("/admin/departments/<int:department_id>/status", methods=["POST"])
@roles("Super Admin", "System Administrator")
@permissions_required("departments.manage")
def department_status(department_id):
    status = request.form.get("status", "")
    if status not in ("Proposed", "Active", "Inactive"):
        abort(400)
    with connect() as db:
        dept = db.execute("SELECT * FROM departments WHERE id=?", (department_id,)).fetchone()
        if not dept: abort(404)
        db.execute("UPDATE departments SET status=? WHERE id=?", (status, department_id))
        audit("UPDATE_DEPARTMENT_STATUS", dept["code"], f"{dept['status']} -> {status}",db=db)
    flash("Department status updated.", "success")
    return redirect(url_for("department_management"))

@app.route("/admin/staff", methods=["GET", "POST"])
@roles("Super Admin", "Institution Owner", "System Administrator", "HR Officer")
@permissions_required("staff.manage")
def staff_management():
    with connect() as db:
        departments = db.execute("SELECT id,code,name FROM departments WHERE status='Active' ORDER BY name").fetchall()
        if request.method == "POST":
            f = request.form
            required = [f.get("staff_no","").strip(), f.get("first_name","").strip(),
                        f.get("last_name","").strip(), f.get("position","").strip()]
            if not all(required):
                flash("Staff number, first name, last name na position vinahitajika.", "error")
            else:
                user_id = None
                username = f.get("username", "").strip()
                password = f.get("password", "")
                account_role = f.get("account_role", "")
                if username or password:
                    if not username or len(password) < 10 or account_role not in SAFE_STAFF_ROLES:
                        flash("Kwa account: weka username, password ya angalau herufi 10 na role isiyo privileged.", "error")
                        return render_template("admin_staff.html", departments=departments, staff=[], staff_roles=SAFE_STAFF_ROLES)
                    if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                        flash("Username tayari imetumika.", "error")
                        return redirect(url_for("staff_management"))
                    cur = db.execute("INSERT INTO users(username,password_hash,role,department_id) VALUES(?,?,?,?)",
                                     (username, generate_password_hash(password), account_role, f.get("department_id") or None))
                    user_id = cur.lastrowid
                    link_user_role(db, user_id, account_role)
                try:
                    db.execute("""INSERT INTO staff_profiles(staff_no,first_name,middle_name,last_name,email,phone,
                                  department_id,position,qualification,employment_status,campus,user_id)
                                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                               (required[0], required[1], f.get("middle_name","").strip(), required[2],
                                f.get("email","").strip(), f.get("phone","").strip(), f.get("department_id") or None,
                                required[3], f.get("qualification","").strip(), f.get("employment_status","Active"),
                                f.get("campus","").strip(), user_id))
                    staff_row = db.execute("SELECT id FROM staff_profiles WHERE staff_no=?", (required[0],)).fetchone()
                    if user_id:
                        db.execute("UPDATE users SET staff_id=? WHERE id=?", (staff_row["id"], user_id))
                    audit("REGISTER_STAFF", required[0], f"position={required[3]}; account={username or 'none'}",db=db)
                    flash("Staff profile registered.", "success")
                except Exception:
                    if user_id: db.execute("DELETE FROM users WHERE id=?", (user_id,))
                    flash("Staff haijasajiliwa. Staff number inaweza kuwa imetumika.", "error")
        rows = db.execute("""SELECT s.*,d.name department,u.username FROM staff_profiles s
                             LEFT JOIN departments d ON d.id=s.department_id
                             LEFT JOIN users u ON u.id=s.user_id ORDER BY s.id DESC""").fetchall()
    return render_template("admin_staff.html", departments=departments, staff=rows, staff_roles=SAFE_STAFF_ROLES)

@app.errorhandler(403)
def forbidden(e): return render_template("error.html",code=403,message="Huna ruhusa ya ukurasa huu."),403
@app.errorhandler(404)
def missing(e): return render_template("error.html",code=404,message="Ukurasa haujapatikana."),404

import sys
sys.modules.setdefault("app", sys.modules[__name__])
import catalog_routes  # registers additive P1 course catalogue routes
import finance_routes  # registers encrypted NMB/CRDB finance configuration
import bank_uat  # registers isolated internal bank UAT simulator

if __name__=="__main__":
    seed()
    app.run(host=os.environ.get("HOST","127.0.0.1"),port=int(os.environ.get("PORT","5000")))
