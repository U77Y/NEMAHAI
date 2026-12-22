import os, tempfile, unittest
os.environ["SECRET_KEY"]="test-secret-key"
from app import app, seed
from models import DB_PATH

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
    def test_student_login_and_private_dashboard(self):
        r=self.login("student1")
        self.assertEqual(r.status_code,200)
        self.assertIn(b"Amina",r.data)
    def test_role_access_control(self):
        self.login("student1")
        self.assertEqual(self.client.get("/settings/integrations").status_code,403)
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
