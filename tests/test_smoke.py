import os, tempfile, unittest
os.environ["SECRET_KEY"]="test-secret-key"
from app import app, seed
from models import DB_PATH
from werkzeug.security import generate_password_hash

class CMISEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.NamedTemporaryFile(delete=False); self.tmp.close()
        os.environ["NEMAHAI_DB"]=self.tmp.name
        import models
        models.DB_PATH=self.tmp.name
        app.config["TESTING"]=True
        app.config["WTF_CSRF_ENABLED"]=False
        seed()
        self.client=app.test_client()
    def tearDown(self):
        import models
        try: os.unlink(self.tmp.name)
        except OSError: pass
    def login(self,user):
        return self.client.post("/login",data={"username":user,"password":"123456"},follow_redirects=True)

    def test_legacy_users_table_migrates_department_columns(self):
        import sqlite3, models
        legacy = tempfile.NamedTemporaryFile(delete=False)
        legacy.close()
        conn = sqlite3.connect(legacy.name)
        conn.execute("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,role TEXT NOT NULL,student_id INTEGER,active INTEGER DEFAULT 1)")
        conn.commit()
        conn.close()
        original = models.DB_PATH
        try:
            models.DB_PATH = legacy.name
            models.init_db()
            with models.connect() as db:
                columns = {row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()}
                self.assertIn("department_id", columns)
                self.assertIn("staff_id", columns)
                self.assertGreater(db.execute("SELECT COUNT(*) n FROM roles").fetchone()["n"], 0)
        finally:
            models.DB_PATH = original
            os.unlink(legacy.name)

    def test_student_login_and_private_dashboard(self):
        r=self.login("student1")
        self.assertEqual(r.status_code,200)
        self.assertIn(b"Amina",r.data)
    def test_role_access_control(self):
        self.login("student1")
        self.assertEqual(self.client.get("/settings/integrations").status_code,403)

    def make_user(self, username, role):
        import models
        with models.connect() as db:
            cur = db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                             (username, generate_password_hash("123456"), role))
            role_row = db.execute("SELECT id FROM roles WHERE name=?", (role,)).fetchone()
            if role_row:
                db.execute("INSERT OR IGNORE INTO user_roles(user_id,role_id) VALUES(?,?)",
                           (cur.lastrowid, role_row["id"]))

    def test_student_cannot_access_user_or_department_admin(self):
        self.login("student1")
        self.assertEqual(self.client.get("/admin/users").status_code, 403)
        self.assertEqual(self.client.get("/admin/departments").status_code, 403)

    def test_system_admin_cannot_create_privileged_account(self):
        self.make_user("sysadmin_test", "System Administrator")
        self.login("sysadmin_test")
        response = self.client.post("/admin/users", data={
            "username": "try_owner", "password": "LongPassword!2026",
            "role": "Institution Owner"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        import models
        with models.connect() as db:
            self.assertIsNone(db.execute("SELECT id FROM users WHERE username='try_owner'").fetchone())

    def test_super_admin_can_create_normal_user(self):
        self.make_user("superadmin_test", "Super Admin")
        self.login("superadmin_test")
        response = self.client.post("/admin/users", data={
            "username": "lecturer_test", "password": "LongPassword!2026",
            "role": "Lecturer"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        import models
        with models.connect() as db:
            row = db.execute("SELECT role FROM users WHERE username='lecturer_test'").fetchone()
            self.assertEqual(row["role"], "Lecturer")

    def test_hr_can_register_staff_with_login(self):
        self.make_user("hr_test", "HR Officer")
        import models
        with models.connect() as db:
            dept = db.execute("SELECT id FROM departments ORDER BY id LIMIT 1").fetchone()
            db.execute("UPDATE departments SET status='Active' WHERE id=?", (dept["id"],))
        self.login("hr_test")
        response = self.client.post("/admin/staff", data={
            "staff_no": "NEM-STAFF-001", "first_name": "Test", "last_name": "Lecturer",
            "position": "Lecturer", "department_id": str(dept["id"]),
            "username": "lecturer_login", "password": "LongPassword!2026",
            "account_role": "Lecturer"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with models.connect() as db:
            row = db.execute("SELECT s.staff_no,u.username FROM staff_profiles s JOIN users u ON u.id=s.user_id WHERE s.staff_no='NEM-STAFF-001'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["username"], "lecturer_login")

    def test_role_assignment_is_read_from_database_not_stale_session(self):
        self.make_user("revoked_admin", "Super Admin")
        self.login("revoked_admin")
        import models
        with models.connect() as db:
            db.execute("DELETE FROM user_roles WHERE user_id=(SELECT id FROM users WHERE username='revoked_admin')")
        self.assertEqual(self.client.get("/admin/users").status_code, 403)

    def test_permission_table_is_enforced(self):
        self.make_user("restricted_admin", "Super Admin")
        self.login("restricted_admin")
        import models
        with models.connect() as db:
            db.execute("DELETE FROM role_permissions WHERE role_id=(SELECT id FROM roles WHERE name='Super Admin') AND permission_id=(SELECT id FROM permissions WHERE code='users.manage')")
        self.assertEqual(self.client.get("/admin/users").status_code, 403)

    def test_audit_logs_are_append_only(self):
        import models, sqlite3
        with models.connect() as db:
            db.execute("INSERT INTO audit_logs(username,role,action,target) VALUES('tester','Tester','TEST','record')")
            row = db.execute("SELECT id FROM audit_logs WHERE target='record'").fetchone()
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE audit_logs SET target='changed' WHERE id=?", (row["id"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM audit_logs WHERE id=?", (row["id"],))

    def test_csrf_rejects_post_without_token(self):
        app.config["WTF_CSRF_ENABLED"] = True
        try:
            response = self.client.post("/login", data={"username":"student1","password":"123456"})
            self.assertEqual(response.status_code, 400)
        finally:
            app.config["WTF_CSRF_ENABLED"] = False

    def test_production_requires_secret_key(self):
        import subprocess, sys
        env = os.environ.copy()
        env["NEMAHAI_ENV"] = "production"
        env.pop("SECRET_KEY", None)
        result = subprocess.run([sys.executable, "-c", "import app"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SECRET_KEY must be configured", result.stderr)

    def test_role_assignment_is_checked_against_database(self):
        self.make_user("revoked_admin", "Super Admin")
        self.login("revoked_admin")
        import models
        with models.connect() as db:
            db.execute("DELETE FROM user_roles WHERE user_id=(SELECT id FROM users WHERE username='revoked_admin')")
        self.assertEqual(self.client.get("/admin/users").status_code,403)

    def test_permission_table_is_enforced(self):
        self.make_user("restricted_admin", "Super Admin")
        self.login("restricted_admin")
        import models
        with models.connect() as db:
            db.execute("DELETE FROM role_permissions WHERE role_id=(SELECT id FROM roles WHERE name='Super Admin') AND permission_id=(SELECT id FROM permissions WHERE code='users.manage')")
        self.assertEqual(self.client.get("/admin/users").status_code,403)

    def test_audit_logs_are_append_only(self):
        import models, sqlite3
        with models.connect() as db:
            db.execute("INSERT INTO audit_logs(username,role,action,target) VALUES('tester','Tester','TEST','record')")
            row=db.execute("SELECT id FROM audit_logs WHERE target='record'").fetchone()
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE audit_logs SET target='changed' WHERE id=?",(row["id"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM audit_logs WHERE id=?",(row["id"],))

    def test_csrf_rejects_post_without_token(self):
        app.config["WTF_CSRF_ENABLED"]=True
        try:
            response=self.client.post("/login",data={"username":"student1","password":"123456"})
            self.assertEqual(response.status_code,400)
        finally:
            app.config["WTF_CSRF_ENABLED"]=False

    def test_production_requires_secret_key(self):
        import subprocess, sys
        env=os.environ.copy()
        env["NEMAHAI_ENV"]="production"
        env.pop("SECRET_KEY",None)
        result=subprocess.run([sys.executable,"-c","import app"],env=env,capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("SECRET_KEY must be configured",result.stderr)

    def test_invoice_sandbox_payment_and_exam_slip(self):
        self.login("student1")
        r=self.client.post("/invoices/new",data={"fee_type":"School Fee"},follow_redirects=True)
        self.assertEqual(r.status_code,200)
        import models
        with models.connect() as db:
            inv=db.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 1").fetchone()
        self.assertIsNotNone(inv)
        self.assertEqual(inv["bank_code"], "NMB")
        self.client.post("/invoices/new",data={"fee_type":"School Fee"},follow_redirects=True)
        with models.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM invoices WHERE student_id=? AND fee_type='School Fee' AND status!='Paid'",(inv["student_id"],)).fetchone()["n"],1)
        r=self.client.post(f"/sandbox/pay/{inv['id']}",data={"amount":inv["amount"]},follow_redirects=True)
        self.assertEqual(r.status_code,200)
        r=self.client.get("/exam-slip")
        self.assertEqual(r.status_code,200)
        self.assertIn(b"Exam Number",r.data)

    def test_course_fee_versions_are_preserved(self):
        self.make_user("course_admin", "Super Admin")
        self.login("course_admin")
        response = self.client.post("/admin/courses", data={
            "code": "NIT", "name": "Diploma in Information Technology",
            "duration_years": "3", "description": "Test programme"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        import models
        with models.connect() as db:
            course = db.execute("SELECT * FROM courses WHERE code='NIT'").fetchone()
        self.assertIsNotNone(course)
        path = "/admin/courses/" + str(course["id"]) + "/fees"
        first = self.client.post(path, data={
            "academic_year": "2026/2027", "admission_fee": "170000",
            "school_fee": "300000", "tuition_fee": "1400000",
            "instalment_count": "4", "activate": "yes"
        }, follow_redirects=True)
        self.assertEqual(first.status_code, 200)
        second = self.client.post(path, data={
            "academic_year": "2026/2027", "admission_fee": "180000",
            "school_fee": "320000", "tuition_fee": "1500000",
            "instalment_count": "5", "activate": "yes"
        }, follow_redirects=True)
        self.assertEqual(second.status_code, 200)
        with models.connect() as db:
            rows = db.execute("SELECT version,annual_fee,status FROM course_fee_structures WHERE course_id=? ORDER BY version", (course["id"],)).fetchall()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["annual_fee"], 1870000)
            self.assertEqual(rows[0]["status"], "Retired")
            self.assertEqual(rows[1]["annual_fee"], 2000000)
            self.assertEqual(rows[1]["status"], "Active")
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM schema_migrations WHERE version=1").fetchone()["n"], 1)
        backup_dir = os.environ.get("NEMAHAI_BACKUP_DIR", str(models.DB_PATH) + ".backups")
        self.assertTrue(os.path.isdir(backup_dir))
        self.assertTrue(any(name.startswith("pre-course-catalog-v1-") for name in os.listdir(backup_dir)))

    def test_student_cannot_manage_courses(self):
        self.login("student1")
        self.assertEqual(self.client.get("/admin/courses").status_code, 403)

    def test_admission_links_student_to_active_course_fee(self):
        self.make_user("course_admin", "Super Admin")
        self.login("course_admin")
        self.client.post("/admin/courses", data={"code":"BUS","name":"Diploma in Business","duration_years":"2"})
        import models
        with models.connect() as db:
            course = db.execute("SELECT id FROM courses WHERE code='BUS'").fetchone()
        self.client.post("/admin/courses/" + str(course["id"]) + "/fees", data={
            "academic_year":"2026/2027","admission_fee":"100000","school_fee":"200000",
            "tuition_fee":"700000","instalment_count":"4","activate":"yes"
        })
        self.client.post("/admin/courses/" + str(course["id"]) + "/status", data={"status":"Active"})
        self.make_user("registrar_test", "Admissions / Registrar")
        self.login("registrar_test")
        response = self.client.post("/admin/students", data={
            "first_name":"Neema","last_name":"Test","dob":"2002-01-01","phone":"0712345678",
            "course_id":str(course["id"]),"study_year":"1","semester":"1","category":"Private"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with models.connect() as db:
            student = db.execute("SELECT * FROM students WHERE first_name='Neema' AND last_name='Test'").fetchone()
            self.assertEqual(student["student_id"].split("/")[2], "BUS")
            self.assertEqual(student["course_id"], course["id"])
            fee = db.execute("SELECT annual_fee FROM course_fee_structures WHERE id=?", (student["fee_structure_id"],)).fetchone()
            self.assertEqual(fee["annual_fee"], 1000000)

    def test_admission_rejects_course_without_active_fee(self):
        self.make_user("registrar_test", "Admissions / Registrar")
        self.login("registrar_test")
        response = self.client.post("/admin/students", data={
            "first_name":"Asha","last_name":"NoCourse","dob":"2002-01-01","phone":"0711111111",
            "course_id":"999","study_year":"1","semester":"1"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        import models
        with models.connect() as db:
            self.assertIsNone(db.execute("SELECT id FROM students WHERE first_name='Asha'").fetchone())

if __name__=="__main__": unittest.main()
