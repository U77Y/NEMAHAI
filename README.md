# NEMAHAI CMIS

Mobile-first full-stack College Management Information System using Flask, SQLite, HTML, CSS and JavaScript.

## Run
```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000.

## Demo accounts
All use password `123456`: student1, finance1, academic1, hod1, dev1.

## Payment integration status
The sandbox callback simulates payment confirmation. It is not connected to NMB and does not validate a real bank signature. Do not expose sandbox mode publicly or use it to record real funds. Live NMB integration requires the official API endpoint, credentials, callback contract and signature-verification specification from NMB. Change demo passwords and configure a persistent strong SECRET_KEY before deployment.

## Implemented baseline
Role-based login, student registry with duplicate warning, academic year/semester and fee settings, School Fee and 50/30/20 tuition invoice creation, partial/exact invoice modes, sandbox payment processing, receipt records, exam eligibility and exam slip, finance summary reports, student requests, developer integration settings and audit logging.

## Not yet production-complete
The current baseline is not the full institutional SIMS yet. Complete course catalogue/registration, academic result entry and approval, detailed receipt browsing/printing, fee carry-forward/credit allocation, NACTVET/NHIF integrations, accommodation, HR, procurement, stores, library, graduation/clearance workflows, live bank payment integration, complete academic workflows, full test coverage and production deployment controls still require implementation and verification.

## Secure bank configuration (foundation)

The Admin area now has **Finance → Bank Configuration** for NMB and CRDB. Bank credentials (Merchant ID, API Key, API Secret and account number) are encrypted at rest with Fernet. Secret fields are write-only and are not returned to the browser. Base URL and callback URL must use HTTPS.

Generate a key once on the Ubuntu server:
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
Set it as an environment variable before starting the app:
```bash
export NEMAHAI_CREDENTIALS_KEY='PASTE_GENERATED_KEY_HERE'
```
On Windows PowerShell:
```powershell
$env:NEMAHAI_CREDENTIALS_KEY = "PASTE_GENERATED_KEY_HERE"
```

**Important:** keep this key outside GitHub and the database, store a protected offline backup, and use the same key after every restart. If the key is lost, encrypted credentials cannot be recovered. Do not paste real bank credentials into GitHub, Colab notebooks, or chat.

This is configuration storage only. It does **not** connect to NMB/CRDB, verify bank signatures, create real control numbers, or accept live payments. Live mode must remain unused until the official bank API specifications, credentials, callback authentication/signature verification, idempotency rules and end-to-end bank testing are completed.


## Internal bank UAT simulator (development only)

The Admin navigation includes **Bank UAT Simulator**. It creates isolated fake-student cases in separate `bank_uat_cases`, `bank_uat_transactions` and `bank_uat_events` tables. These records do not enter the real student invoice/payment/receipt tables.

Current internal routing rules:
- NMB: Admission Fee, School Fee, Tuition.
- CRDB: Other Fee(s), SUPP, Carry Fee.

The simulator supports multiple instalments against one unchanged UAT control number, partial balances, closure at zero balance, rejection of overpayments and closed numbers, and duplicate transaction-reference protection. UAT database schema version 3 is additive and creates a verified SQLite backup before migration.

**This simulator is not a bank API integration and does not certify NMB/CRDB UAT.** The production invoice/payment ledger and bank callback integration still require separate implementation, official bank API specifications, callback authentication/signature rules and end-to-end bank testing. Keep live mode disabled until those requirements are met.


## Student invoice payment ledger (sandbox foundation)

Student invoices now carry an additive `bank_code` field (schema migration version 4). New invoices route to NMB for Admission Fee, School Fee and Tuition; CRDB for Other Fee(s), SUPP, Carry Fee, Retake Fee and Repeater Fee. An outstanding invoice is reused instead of creating a second active control number for the same student, academic year, semester and fee type.

The sandbox ledger applies each payment atomically (`BEGIN IMMEDIATE`), rejects duplicate transaction references, wrong-bank callbacks, overpayments, cancelled/closed control numbers, and simulated payments when the selected bank mode is `live`. Partial instalments keep the original control number until the invoice is fully paid. Payments, receipts, invoice balance/status and audit events are committed together.

Sandbox callback authentication:
- NMB: set `NMB_SANDBOX_TOKEN`; send it in `X-Sandbox-Token`.
- CRDB: set `CRDB_SANDBOX_TOKEN`; send it in `X-Sandbox-Token`.

Routes are `/api/nmb/callback` and `/api/crdb/callback`. These are development callback endpoints only. **No real bank API is connected or certified.** Keep bank mode on sandbox until official bank API documentation, credentials, callback signature rules, and bank UAT certification are complete.
