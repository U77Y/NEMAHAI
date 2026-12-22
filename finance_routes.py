"""Secure bank configuration foundation. No live bank API calls are made here."""
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from flask import abort, flash, redirect, render_template, request, session, url_for

from app import app, audit, connect, roles

BANKS = ("NMB", "CRDB")
SCHEMA_VERSION = 2


def _cipher():
    key = os.environ.get("NEMAHAI_CREDENTIALS_KEY", "").strip()
    if not key:
        raise RuntimeError("NEMAHAI_CREDENTIALS_KEY haijawekwa. Bank credentials hazijahifadhiwa.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, TypeError, UnicodeEncodeError) as exc:
        raise RuntimeError("NEMAHAI_CREDENTIALS_KEY si Fernet key halali.") from exc


def _encrypt(value):
    return _cipher().encrypt((value or "").encode("utf-8")).decode("ascii")


def ensure_finance_schema():
    """Add the bank configuration table after making a verified SQLite backup."""
    db_path = Path(os.environ.get("NEMAHAI_DB", str(Path(__file__).with_name("nemahai.db"))))
    with connect() as db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        applied = db.execute(
            "SELECT 1 FROM schema_migrations WHERE version=?", (SCHEMA_VERSION,)
        ).fetchone() if exists else None
        if applied:
            return

    if db_path.exists() and db_path.stat().st_size:
        backup_dir = Path(os.environ.get("NEMAHAI_BACKUP_DIR", str(db_path) + ".backups"))
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"pre-bank-config-v{SCHEMA_VERSION}-{stamp}.sqlite3"
        source = sqlite3.connect(str(db_path))
        destination = sqlite3.connect(str(backup_path))
        try:
            source.backup(destination)
            check = destination.execute("PRAGMA integrity_check").fetchone()[0]
            if check != "ok":
                raise RuntimeError(f"Backup integrity check failed: {check}")
        finally:
            destination.close()
            source.close()

    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY, name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS bank_integrations (
            bank_code TEXT PRIMARY KEY CHECK(bank_code IN ('NMB','CRDB')),
            mode TEXT NOT NULL DEFAULT 'sandbox' CHECK(mode IN ('sandbox','live')),
            merchant_id_enc TEXT NOT NULL DEFAULT '',
            api_key_enc TEXT NOT NULL DEFAULT '',
            api_secret_enc TEXT NOT NULL DEFAULT '',
            base_url TEXT NOT NULL DEFAULT '',
            callback_url TEXT NOT NULL DEFAULT '',
            account_enc TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
            updated_by INTEGER,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(?,?)",
                   (SCHEMA_VERSION, "encrypted NMB and CRDB configuration"))
        for bank in BANKS:
            db.execute("INSERT OR IGNORE INTO bank_integrations(bank_code) VALUES(?)", (bank,))


def _masked_config(row):
    return {
        "bank_code": row["bank_code"], "mode": row["mode"],
        "merchant_id_set": bool(row["merchant_id_enc"]),
        "api_key_set": bool(row["api_key_enc"]),
        "api_secret_set": bool(row["api_secret_enc"]),
        "account_set": bool(row["account_enc"]),
        "base_url": row["base_url"], "callback_url": row["callback_url"],
        "enabled": bool(row["enabled"]), "updated_at": row["updated_at"],
    }


@app.route("/admin/finance/banks", methods=["GET", "POST"])
@roles("Super Admin", "Institution Owner", "System Administrator")
def bank_configuration():
    ensure_finance_schema()
    if request.method == "POST":
        bank = request.form.get("bank_code", "").strip().upper()
        mode = request.form.get("mode", "sandbox")
        if bank not in BANKS or mode not in ("sandbox", "live"):
            abort(400)
        base_url = request.form.get("base_url", "").strip()
        callback_url = request.form.get("callback_url", "").strip()
        for label, value in (("Base URL", base_url), ("Callback URL", callback_url)):
            if value:
                parsed = urlparse(value)
                if parsed.scheme != "https" or not parsed.netloc:
                    flash(f"{label} lazima iwe HTTPS URL kamili.", "error")
                    return redirect(url_for("bank_configuration"))
        try:
            cipher = _cipher()
        except RuntimeError as exc:
            flash(str(exc), "error")
            return redirect(url_for("bank_configuration"))

        with connect() as db:
            old = db.execute("SELECT * FROM bank_integrations WHERE bank_code=?", (bank,)).fetchone()
            if not old:
                abort(404)
            # Empty secret inputs mean retain the previously encrypted value.
            values = {
                "merchant_id_enc": request.form.get("merchant_id", "").strip(),
                "api_key_enc": request.form.get("api_key", "").strip(),
                "api_secret_enc": request.form.get("api_secret", "").strip(),
                "account_enc": request.form.get("account", "").strip(),
            }
            encrypted = {}
            for column, value in values.items():
                encrypted[column] = cipher.encrypt(value.encode("utf-8")).decode("ascii") if value else old[column]
            enabled = 1 if request.form.get("enabled") == "yes" else 0
            db.execute("""UPDATE bank_integrations SET mode=?,merchant_id_enc=?,api_key_enc=?,
                api_secret_enc=?,base_url=?,callback_url=?,account_enc=?,enabled=?,
                updated_by=?,updated_at=CURRENT_TIMESTAMP WHERE bank_code=?""",
                (mode, encrypted["merchant_id_enc"], encrypted["api_key_enc"],
                 encrypted["api_secret_enc"], base_url, callback_url,
                 encrypted["account_enc"], enabled, session["user_id"], bank))
            audit("UPDATE_BANK_CONFIGURATION", bank,
                  f"mode={mode}; enabled={enabled}; secrets_encrypted=true", db=db)
        flash(f"Configuration ya {bank} imehifadhiwa kwa usalama.", "success")
        return redirect(url_for("bank_configuration"))

    with connect() as db:
        rows = db.execute("SELECT * FROM bank_integrations ORDER BY bank_code").fetchall()
    return render_template("admin_bank_config.html", banks=[_masked_config(row) for row in rows])
