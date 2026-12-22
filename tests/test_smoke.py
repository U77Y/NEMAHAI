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
        seed()
        app.config["TESTING"]=True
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
            db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                       (username, generate_password_hash("123456"), role))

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

    def test_invoice_sandbox_payment_and_exam_slip(self):
        self.login("student1")
        r=self.client.post("/invoices/new",data={"fee_type":"School Fee"},follow_redirects=True)
        self.assertEqual(r.status_code,200)
        import models
        with models.connect() as db:
            inv=db.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 1").fetchone()
        self.assertIsNotNone(inv)
        r=self.client.post(f"/sandbox/pay/{inv['id']}",data={"amount":inv["amount"]},follow_redirects=True)
        self.assertEqual(r.status_code,200)
        r=self.client.get("/exam-slip")
        self.assertEqual(r.status_code,200)
        self.assertIn(b"Exam Number",r.data)

if __name__=="__main__": unittest.main()
