import os
import tempfile
import unittest

from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "finance-test-secret")
os.environ["NEMAHAI_CREDENTIALS_KEY"] = Fernet.generate_key().decode("ascii")

from app import app, seed
from models import connect


class BankConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        os.environ["NEMAHAI_DB"] = self.tmp.name
        import models
        models.DB_PATH = self.tmp.name
        app.config["TESTING"] = True
        app.config["WTF_CSRF_ENABLED"] = False
        seed()
        with connect() as db:
            cur = db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                ("bank_admin", generate_password_hash("TestPassword!2026"), "Super Admin"))
            role = db.execute("SELECT id FROM roles WHERE name='Super Admin'").fetchone()
            db.execute("INSERT OR IGNORE INTO user_roles(user_id,role_id) VALUES(?,?)",
                (cur.lastrowid, role["id"]))
        self.client = app.test_client()

    def tearDown(self):
        import models
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass
        models.DB_PATH = os.environ.get("NEMAHAI_DB", models.DB_PATH)

    def login(self, username, password):
        return self.client.post("/login", data={"username": username, "password": password})

    def test_admin_can_save_encrypted_nmb_and_crdb_configuration(self):
        self.login("bank_admin", "TestPassword!2026")
        for bank in ("NMB", "CRDB"):
            response = self.client.post("/admin/finance/banks", data={
                "bank_code": bank, "mode": "sandbox",
                "merchant_id": bank + "-MERCHANT-SECRET",
                "api_key": bank + "-API-KEY-SECRET",
                "api_secret": bank + "-API-SECRET-SECRET",
                "base_url": "https://sandbox.bank.example/api",
                "callback_url": "https://college.example/callback/" + bank.lower(),
                "account": "1234567890", "enabled": "yes"
            }, follow_redirects=True)
            self.assertEqual(response.status_code, 200)
        with connect() as db:
            rows = db.execute("SELECT * FROM bank_integrations ORDER BY bank_code").fetchall()
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertNotIn("API-KEY-SECRET", row["api_key_enc"])
                self.assertNotIn("API-SECRET-SECRET", row["api_secret_enc"])
                self.assertTrue(row["enabled"])
                self.assertEqual(Fernet(os.environ["NEMAHAI_CREDENTIALS_KEY"].encode()).decrypt(
                    row["api_key_enc"].encode()).decode(), row["bank_code"] + "-API-KEY-SECRET")

    def test_bank_secrets_are_never_rendered_back(self):
        self.login("bank_admin", "TestPassword!2026")
        self.client.post("/admin/finance/banks", data={
            "bank_code": "NMB", "api_key": "TOP-SECRET-KEY",
            "api_secret": "TOP-SECRET", "base_url": "https://sandbox.example/api",
            "callback_url": "https://college.example/callback"
        })
        response = self.client.get("/admin/finance/banks")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"TOP-SECRET", response.data)

    def test_student_cannot_access_bank_configuration(self):
        self.login("student1", "123456")
        self.assertEqual(self.client.get("/admin/finance/banks").status_code, 403)


if __name__ == "__main__":
    unittest.main()
