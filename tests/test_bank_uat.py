import os
import tempfile
import unittest

from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "bank-uat-test-secret")

from app import app, seed
import models
from models import connect


class BankUATSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        os.environ["NEMAHAI_DB"] = self.tmp.name
        models.DB_PATH = self.tmp.name
        app.config["TESTING"] = True
        app.config["WTF_CSRF_ENABLED"] = False
        seed()
        with connect() as db:
            cur = db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                ("uat_admin", generate_password_hash("UatPassword!2026"), "Super Admin"))
            role = db.execute("SELECT id FROM roles WHERE name='Super Admin'").fetchone()
            db.execute("INSERT OR IGNORE INTO user_roles(user_id,role_id) VALUES(?,?)",
                (cur.lastrowid, role["id"]))
        self.client = app.test_client()
        self.client.post("/login", data={"username":"uat_admin","password":"UatPassword!2026"})

    def tearDown(self):
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass
        models.DB_PATH = os.environ.get("NEMAHAI_DB", models.DB_PATH)

    def create_case(self, amount=170000, fee_type="Admission Fee"):
        response = self.client.post("/admin/finance/uat", data={
            "action":"create", "fake_student_name":"Juma UAT",
            "fee_type":fee_type, "amount":str(amount)
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with connect() as db:
            return db.execute("SELECT * FROM bank_uat_cases ORDER BY id DESC LIMIT 1").fetchone()

    def pay(self, case, amount, ref):
        return self.client.post("/admin/finance/uat", data={
            "action":"pay", "case_id":str(case["id"]),
            "amount":str(amount), "transaction_ref":ref
        }, follow_redirects=True)

    def test_five_uat_scenarios_same_control_number_instalments_and_close(self):
        case = self.create_case()
        control = case["control_number"]
        self.assertEqual(case["bank_code"], "NMB")
        self.assertTrue(control.startswith("UAT-NMB-"))
        self.assertEqual(self.pay(case, 50000, "UAT-TX-001").status_code, 200)
        self.assertEqual(self.pay(case, 70000, "UAT-TX-002").status_code, 200)
        self.assertEqual(self.pay(case, 50000, "UAT-TX-003").status_code, 200)
        with connect() as db:
            final = db.execute("SELECT * FROM bank_uat_cases WHERE id=?", (case["id"],)).fetchone()
            txs = db.execute("SELECT * FROM bank_uat_transactions WHERE case_id=? ORDER BY id", (case["id"],)).fetchall()
            self.assertEqual(final["control_number"], control)
            self.assertEqual(final["paid"], 170000)
            self.assertEqual(final["status"], "PAID")
            self.assertIsNotNone(final["closed_at"])
            self.assertEqual([t["amount"] for t in txs], [50000,70000,50000])
        self.assertEqual(self.pay(case, 10000, "UAT-TX-004").status_code, 200)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM bank_uat_transactions WHERE case_id=?", (case["id"],)).fetchone()["n"], 3)
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM bank_uat_events WHERE case_id=? AND event_type='PAYMENT_ACCEPTED'", (case["id"],)).fetchone()["n"], 3)

    def test_crdb_routing_and_unknown_fee_rejected(self):
        case = self.create_case(80000, "SUPP")
        self.assertEqual(case["bank_code"], "CRDB")
        response = self.client.post("/admin/finance/uat", data={
            "action":"create", "fake_student_name":"Fake", "fee_type":"Unknown Charge", "amount":"1000"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        with connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM bank_uat_cases").fetchone()["n"], 1)

    def test_duplicate_transaction_reference_is_not_applied_twice(self):
        case = self.create_case(100000)
        self.pay(case, 25000, "SAME-REF")
        self.pay(case, 25000, "SAME-REF")
        with connect() as db:
            row = db.execute("SELECT paid FROM bank_uat_cases WHERE id=?", (case["id"],)).fetchone()
            self.assertEqual(row["paid"], 25000)
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM bank_uat_transactions WHERE case_id=?", (case["id"],)).fetchone()["n"], 1)

    def test_overpayment_is_rejected_without_mutating_ledger(self):
        case = self.create_case(100000)
        self.pay(case, 100001, "OVERPAY")
        with connect() as db:
            row = db.execute("SELECT paid,status FROM bank_uat_cases WHERE id=?", (case["id"],)).fetchone()
            self.assertEqual(row["paid"], 0)
            self.assertEqual(row["status"], "OPEN")

    def test_student_cannot_open_uat_console(self):
        self.client.post("/logout")
        self.client.post("/login", data={"username":"student1","password":"123456"})
        self.assertEqual(self.client.get("/admin/finance/uat").status_code, 403)


if __name__ == "__main__":
    unittest.main()
