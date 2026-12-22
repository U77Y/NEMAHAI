"""Student invoice payment ledger with safe sandbox processing only."""
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app import audit, connect
from bank_uat import bank_for_fee

SCHEMA_VERSION = 4


def ensure_payment_ledger_schema():
    db_path = Path(os.environ.get("NEMAHAI_DB", str(Path(__file__).with_name("nemahai.db"))))
    with connect() as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone()
        applied = db.execute("SELECT 1 FROM schema_migrations WHERE version=?", (SCHEMA_VERSION,)).fetchone() if exists else None
        if applied:
            return
    if db_path.exists() and db_path.stat().st_size:
        backup_dir = Path(os.environ.get("NEMAHAI_BACKUP_DIR", str(db_path) + ".backups"))
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"pre-payment-ledger-v{SCHEMA_VERSION}-{stamp}.sqlite3"
        source = sqlite3.connect(str(db_path))
        destination = sqlite3.connect(str(backup_path))
        try:
            source.backup(destination)
            integrity = destination.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"Payment ledger backup integrity check failed: {integrity}")
        finally:
            destination.close()
            source.close()
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY, name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(invoices)").fetchall()}
        if "bank_code" not in columns:
            db.execute("ALTER TABLE invoices ADD COLUMN bank_code TEXT NOT NULL DEFAULT 'NMB'")
        db.execute("CREATE INDEX IF NOT EXISTS idx_invoices_bank_status ON invoices(bank_code,status,cancelled)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_payments_control ON payments(control_number)")
        db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(?,?)",
                   (SCHEMA_VERSION, "invoice bank routing and payment ledger indexes"))


def create_invoice_bank(fee_type):
    bank = bank_for_fee(fee_type)
    if not bank:
        raise ValueError("Fee type haijawekewa bank routing rule.")
    return bank


def process_student_payment(payload, expected_bank):
    """Apply an authenticated sandbox callback atomically to one student invoice."""
    control = str(payload.get("control_number", "")).strip()
    tx = str(payload.get("transaction_ref", "")).strip()
    try:
        amount = int(payload.get("amount", 0))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Invalid payment amount."}, 400
    if not control or not tx or len(tx) > 100 or amount <= 0:
        return {"ok": False, "error": "Control number, transaction reference and positive amount are required."}, 400

    if expected_bank not in ("NMB", "CRDB"):
        return {"ok": False, "error": "Unsupported bank route."}, 400

    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        # Never accept simulated payments when the corresponding bank is configured for live mode.
        legacy_mode = db.execute("SELECT value FROM settings WHERE key=?", (expected_bank.lower() + "_mode",)).fetchone()
        if legacy_mode and legacy_mode["value"].lower() == "live":
            return {"ok": False, "error": "Live mode is selected; sandbox payments are disabled."}, 403
        integration_table = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bank_integrations'"
        ).fetchone()
        if integration_table:
            config = db.execute("SELECT mode FROM bank_integrations WHERE bank_code=?", (expected_bank,)).fetchone()
            if config and config["mode"] == "live":
                return {"ok": False, "error": "Live mode is selected; sandbox payments are disabled."}, 403
        invoice = db.execute(
            "SELECT * FROM invoices WHERE control_number=? AND cancelled=0", (control,)
        ).fetchone()
        if not invoice:
            return {"ok": False, "error": "Unknown or cancelled control number."}, 404
        invoice_bank = invoice["bank_code"] if "bank_code" in invoice.keys() else "NMB"
        if invoice_bank != expected_bank:
            return {"ok": False, "error": f"Wrong bank route. This control number is assigned to {invoice_bank}."}, 409
        if db.execute("SELECT 1 FROM payments WHERE transaction_ref=?", (tx,)).fetchone():
            return {"ok": False, "error": "Duplicate transaction reference."}, 409
        due = int(invoice["amount"]) - int(invoice["paid"])
        if due <= 0 or invoice["status"] == "Paid":
            return {"ok": False, "error": "Namba hii imeshamalizika."}, 409
        if amount > due:
            return {"ok": False, "error": f"Overpayment rejected. Outstanding balance is TZS {due:,}."}, 400
        if invoice["payment_mode"] == "EXACT" and amount != due:
            return {"ok": False, "error": "This invoice requires exact settlement."}, 400

        paid_at = str(payload.get("paid_at") or datetime.now(timezone.utc).isoformat())
        db.execute("""INSERT INTO payments(transaction_ref,invoice_id,control_number,amount,payer,method,paid_at,verified_by,raw_payload)
                      VALUES(?,?,?,?,?,?,?,?,?)""",
                   (tx, invoice["id"], control, amount, str(payload.get("payer", ""))[:120],
                    f"{expected_bank} Sandbox", paid_at, "SANDBOX",
                    __import__("json").dumps(payload, ensure_ascii=False)))
        new_paid = int(invoice["paid"]) + amount
        due_after = int(invoice["amount"]) - new_paid
        status = "Paid" if due_after == 0 else "Partially Paid"
        db.execute("UPDATE invoices SET paid=?,status=? WHERE id=?", (new_paid, status, invoice["id"]))
        student_balance = db.execute(
            "SELECT COALESCE(SUM(amount-paid),0) n FROM invoices WHERE student_id=? AND cancelled=0",
            (invoice["student_id"],)
        ).fetchone()["n"]
        payment_id = db.execute("SELECT id FROM payments WHERE transaction_ref=?", (tx,)).fetchone()["id"]
        receipt = f"RCT-{datetime.now().year}-{__import__('secrets').token_hex(5).upper()}"
        db.execute("INSERT INTO receipts(receipt_no,payment_id,balance_after) VALUES(?,?,?)",
                   (receipt, payment_id, student_balance))
        audit("STUDENT_SANDBOX_PAYMENT", control,
              f"bank={expected_bank}; ref={tx}; amount={amount}; invoice_paid={new_paid}; invoice_balance={due_after}; status={status}; simulated=true",
              db=db)
        return {"ok": True, "simulated": True, "bank_code": expected_bank,
                "receipt_no": receipt, "paid": new_paid, "balance": due_after,
                "student_balance": student_balance, "status": status}, 200
