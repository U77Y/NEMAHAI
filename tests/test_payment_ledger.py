import os
import tempfile
import unittest
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "ledger-test-secret")
from app import app, seed
import models
from models import connect
from payment_ledger import ensure_payment_ledger_schema, process_student_payment, create_invoice_bank


class StudentPaymentLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        os.environ["NEMAHAI_DB"] = self.tmp.name
        models.DB_PATH = self.tmp.name
        app.config["TESTING"] = True
        app.config["WTF_CSRF_ENABLED"] = False
        seed()
        ensure_payment_ledger_schema()
        with connect() as db:
            sid = db.execute("SELECT id FROM students ORDER BY id LIMIT 1").fetchone()["id"]
            db.execute("""INSERT INTO invoices(invoice_no,control_number,student_id,academic_year,semester,
                description,fee_type,payment_mode,amount,bank_code) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                ("INV-LEDGER-1","9943600000001",sid,"2026/2027",1,"Admission Fee","Admission Fee","PARTIAL",170000,"NMB"))
            self.invoice = db.execute("SELECT * FROM invoices WHERE invoice_no='INV-LEDGER-1'").fetchone()

    def tearDown(self):
        try: os.unlink(self.tmp.name)
        except OSError: pass

    def pay(self, amount, ref, bank="NMB"):
        with app.test_request_context("/test-payment"):
            return process_student_payment({"control_number":self.invoice["control_number"],
                "amount":amount,"transaction_ref":ref,"payer":"UAT User"}, bank)

    def test_three_instalments_use_same_student_control_number_and_close(self):
        for amount, ref, expected in [(50000,"LEDGER-1",120000),(70000,"LEDGER-2",50000),(50000,"LEDGER-3",0)]:
            result, status = self.pay(amount, ref)
            self.assertEqual(status, 200)
            self.assertEqual(result["balance"], expected)
        result, status = self.pay(10000,"LEDGER-4")
        self.assertEqual(status, 409)
        self.assertIn("imeshamalizika", result["error"])
        with connect() as db:
            invoice=db.execute("SELECT * FROM invoices WHERE id=?",(self.invoice["id"],)).fetchone()
            self.assertEqual(invoice["paid"],170000)
            self.assertEqual(invoice["status"],"Paid")
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM payments").fetchone()["n"],3)
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM receipts").fetchone()["n"],3)

    def test_crdb_callback_only_processes_crdb_invoice(self):
        with connect() as db:
            sid=db.execute("SELECT id FROM students ORDER BY id LIMIT 1").fetchone()["id"]
            db.execute("""INSERT INTO invoices(invoice_no,control_number,student_id,academic_year,semester,
                description,fee_type,payment_mode,amount,bank_code) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                ("INV-CRDB-1","CRDB-CN-0001",sid,"2026/2027",1,"SUPP","SUPP","PARTIAL",80000,"CRDB"))
            crdb_invoice=db.execute("SELECT * FROM invoices WHERE invoice_no='INV-CRDB-1'").fetchone()
        with app.test_request_context("/test-crdb"):
            result,status=process_student_payment({"control_number":crdb_invoice["control_number"],
                "amount":30000,"transaction_ref":"CRDB-TX-001","payer":"UAT User"},"CRDB")
        self.assertEqual(status,200)
        self.assertEqual(result["bank_code"],"CRDB")
        self.assertEqual(result["balance"],50000)

    def test_duplicate_transaction_reference_is_idempotently_rejected(self):
        self.assertEqual(self.pay(25000,"DUPLICATE")[1],200)
        self.assertEqual(self.pay(25000,"DUPLICATE")[1],409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT paid FROM invoices").fetchone()["paid"],25000)
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM payments").fetchone()["n"],1)

    def test_overpayment_is_rejected(self):
        result,status=self.pay(170001,"TOO-MUCH")
        self.assertEqual(status,400)
        with connect() as db:
            self.assertEqual(db.execute("SELECT paid FROM invoices").fetchone()["paid"],0)
            self.assertEqual(db.execute("SELECT COUNT(*) n FROM payments").fetchone()["n"],0)

    def test_live_mode_disables_simulated_payments(self):
        with connect() as db:
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('nmb_mode','live')")
        result,status=self.pay(1000,"LIVE-BLOCK")
        self.assertEqual(status,403)
        self.assertIn("Live mode",result["error"])
        with connect() as db:
            self.assertEqual(db.execute("SELECT paid FROM invoices").fetchone()["paid"],0)

    def test_wrong_bank_route_is_rejected(self):
        result,status=self.pay(1000,"WRONG-BANK","CRDB")
        self.assertEqual(status,409)
        with connect() as db:
            self.assertEqual(db.execute("SELECT paid FROM invoices").fetchone()["paid"],0)

    def test_fee_types_route_to_the_required_bank(self):
        self.assertEqual(create_invoice_bank("Admission Fee"),"NMB")
        self.assertEqual(create_invoice_bank("Tuition"),"NMB")
        self.assertEqual(create_invoice_bank("Other Fee"),"CRDB")
        self.assertEqual(create_invoice_bank("SUPP"),"CRDB")
        self.assertEqual(create_invoice_bank("Carry Fee"),"CRDB")
        self.assertEqual(create_invoice_bank("Retake Fee"),"CRDB")
        self.assertEqual(create_invoice_bank("Repeater Fee"),"CRDB")
        with self.assertRaises(ValueError): create_invoice_bank("Unknown Fee")


if __name__ == "__main__":
    unittest.main()
