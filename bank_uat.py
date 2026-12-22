"""Isolated internal bank UAT simulator. Never records real payments."""
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import abort, flash, redirect, render_template, request, session, url_for

from app import app, audit, connect, roles

SCHEMA_VERSION = 3
ROUTING = {
    "ADMISSION": "NMB",
    "ADMISSION FEE": "NMB",
    "SCHOOL FEE": "NMB",
    "TUITION": "NMB",
    "OTHER FEE": "CRDB",
    "OTHER FEES": "CRDB",
    "SUPP": "CRDB",
    "SUPP FEE": "CRDB",
    "CARRY": "CRDB",
    "CARRY FEE": "CRDB",
    "RETAKE FEE": "CRDB",
    "REPEATER FEE": "CRDB",
}


def bank_for_fee(fee_type):
    return ROUTING.get(" ".join(str(fee_type or "").upper().replace("_", " ").split()))


def ensure_uat_schema():
    """Create isolated UAT tables after a verified pre-migration SQLite backup."""
    db_path = Path(os.environ.get("NEMAHAI_DB", str(Path(__file__).with_name("nemahai.db"))))
    with connect() as db:
        has_migrations = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        applied = db.execute(
            "SELECT 1 FROM schema_migrations WHERE version=?", (SCHEMA_VERSION,)
        ).fetchone() if has_migrations else None
        if applied:
            return

    if db_path.exists() and db_path.stat().st_size:
        backup_dir = Path(os.environ.get("NEMAHAI_BACKUP_DIR", str(db_path) + ".backups"))
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"pre-bank-uat-v{SCHEMA_VERSION}-{stamp}.sqlite3"
        source = sqlite3.connect(str(db_path))
        destination = sqlite3.connect(str(backup_path))
        try:
            source.backup(destination)
            integrity = destination.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"UAT migration backup integrity check failed: {integrity}")
        finally:
            destination.close()
            source.close()

    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY, name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS bank_uat_cases (
            id INTEGER PRIMARY KEY,
            fake_student_name TEXT NOT NULL,
            fee_type TEXT NOT NULL,
            bank_code TEXT NOT NULL CHECK(bank_code IN ('NMB','CRDB')),
            control_number TEXT NOT NULL UNIQUE,
            amount INTEGER NOT NULL CHECK(amount > 0),
            paid INTEGER NOT NULL DEFAULT 0 CHECK(paid >= 0 AND paid <= amount),
            status TEXT NOT NULL DEFAULT 'OPEN' CHECK(status IN ('OPEN','PARTIAL','PAID','CLOSED')),
            created_by INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            closed_at TEXT
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS bank_uat_transactions (
            id INTEGER PRIMARY KEY,
            transaction_ref TEXT NOT NULL UNIQUE,
            case_id INTEGER NOT NULL REFERENCES bank_uat_cases(id),
            amount INTEGER NOT NULL CHECK(amount > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS bank_uat_events (
            id INTEGER PRIMARY KEY,
            case_id INTEGER NOT NULL REFERENCES bank_uat_cases(id),
            event_type TEXT NOT NULL,
            transaction_ref TEXT,
            amount INTEGER,
            balance_after INTEGER NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_uat_transactions_case ON bank_uat_transactions(case_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_uat_events_case ON bank_uat_events(case_id)")
        db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(?,?)",
                   (SCHEMA_VERSION, "isolated bank UAT simulator and event ledger"))


def _record_payment(case_id, amount, transaction_ref):
    """Apply one fake instalment atomically; transaction_ref is the idempotency key."""
    if amount <= 0 or not transaction_ref or len(transaction_ref) > 100:
        return False, "Kiasi au transaction reference si sahihi.", None
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        case = db.execute("SELECT * FROM bank_uat_cases WHERE id=?", (case_id,)).fetchone()
        if not case:
            return False, "UAT control number haijapatikana.", None
        if db.execute("SELECT 1 FROM bank_uat_transactions WHERE transaction_ref=?",
                      (transaction_ref,)).fetchone():
            return False, "Duplicate transaction reference: malipo haya tayari yamepokelewa.", case
        if case["status"] in ("PAID", "CLOSED") or case["paid"] >= case["amount"]:
            return False, "Namba hii imeshamalizika.", case
        balance = case["amount"] - case["paid"]
        if amount > balance:
            return False, f"Malipo yamekataliwa. Salio ni TZS {balance:,}.", case

        db.execute("""INSERT INTO bank_uat_transactions(transaction_ref,case_id,amount)
                      VALUES(?,?,?)""", (transaction_ref, case_id, amount))
        new_paid = case["paid"] + amount
        new_balance = case["amount"] - new_paid
        new_status = "PAID" if new_balance == 0 else "PARTIAL"
        closed_at = datetime.now(timezone.utc).isoformat() if new_balance == 0 else None
        db.execute("""UPDATE bank_uat_cases SET paid=?,status=?,closed_at=?
                      WHERE id=?""", (new_paid, new_status, closed_at, case_id))
        message = (f"PAID - Balance 0 - Control Number CLOSED"
                   if new_balance == 0 else f"PARTIAL - Balance {new_balance:,}")
        db.execute("""INSERT INTO bank_uat_events(
            case_id,event_type,transaction_ref,amount,balance_after,message)
            VALUES(?,?,?,?,?,?)""",
            (case_id, "PAYMENT_ACCEPTED", transaction_ref, amount, new_balance, message))
        audit("BANK_UAT_PAYMENT", case["control_number"],
              f"bank={case['bank_code']}; ref={transaction_ref}; amount={amount}; balance={new_balance}; status={new_status}", db=db)
        updated = db.execute("SELECT * FROM bank_uat_cases WHERE id=?", (case_id,)).fetchone()
        return True, message, updated


@app.route("/admin/finance/uat", methods=["GET", "POST"])
@roles("Super Admin", "Institution Owner", "System Administrator")
def bank_uat_console():
    ensure_uat_schema()
    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "create":
            name = request.form.get("fake_student_name", "").strip()
            fee_type = request.form.get("fee_type", "").strip()
            try:
                amount = int(request.form.get("amount", "0"))
            except ValueError:
                amount = 0
            bank = bank_for_fee(fee_type)
            if not name or len(name) > 100 or not bank or amount <= 0:
                flash("Jina, aina ya ada na kiasi halali vinahitajika. Fee type isiyojulikana imekataliwa.", "error")
            else:
                with connect() as db:
                    control = f"UAT-{bank}-{secrets.token_hex(6).upper()}"
                    cursor = db.execute("""INSERT INTO bank_uat_cases(
                        fake_student_name,fee_type,bank_code,control_number,amount,created_by)
                        VALUES(?,?,?,?,?,?)""",
                        (name, fee_type, bank, control, amount, session.get("user_id")))
                    case_id = cursor.lastrowid
                    db.execute("""INSERT INTO bank_uat_events(
                        case_id,event_type,balance_after,message)
                        VALUES(?,'CASE_CREATED',?,?)""",
                        (case_id, amount, f"UAT case created; route={bank}; amount={amount}"))
                    audit("CREATE_BANK_UAT_CASE", control,
                          f"fake_student={name}; fee_type={fee_type}; bank={bank}; amount={amount}", db=db)
                flash(f"UAT control number: {control} ({bank}). Hakuna pesa halisi.", "success")
            return redirect(url_for("bank_uat_console"))

        if action == "pay":
            try:
                case_id = int(request.form.get("case_id", "0"))
                amount = int(request.form.get("amount", "0"))
            except ValueError:
                abort(400)
            reference = request.form.get("transaction_ref", "").strip()
            ok, message, _case = _record_payment(case_id, amount, reference)
            flash(message, "success" if ok else "error")
            return redirect(url_for("bank_uat_console"))
        abort(400)

    with connect() as db:
        cases = db.execute("SELECT * FROM bank_uat_cases ORDER BY id DESC LIMIT 100").fetchall()
        events = db.execute("""SELECT e.*,c.control_number,c.fake_student_name
            FROM bank_uat_events e JOIN bank_uat_cases c ON c.id=e.case_id
            ORDER BY e.id DESC LIMIT 150""").fetchall()
    return render_template("admin_bank_uat.html", cases=cases, events=events)
