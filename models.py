import os, sqlite3
from pathlib import Path
DB_PATH=os.environ.get("NEMAHAI_DB",str(Path(__file__).with_name("nemahai.db")))
def connect():
 d=sqlite3.connect(DB_PATH); d.row_factory=sqlite3.Row; d.execute("PRAGMA foreign_keys=ON"); return d
def init_db():
 with connect() as d:
  d.executescript("""
  CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,role TEXT NOT NULL,student_id INTEGER,active INTEGER DEFAULT 1);
  CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY,student_id TEXT UNIQUE NOT NULL,nactvet_number TEXT UNIQUE,first_name TEXT NOT NULL,middle_name TEXT,last_name TEXT NOT NULL,dob TEXT,phone TEXT,email TEXT,programme TEXT NOT NULL,study_year INTEGER DEFAULT 1,semester INTEGER DEFAULT 1,category TEXT DEFAULT 'Private',gender TEXT,address TEXT,guardian TEXT,admission_date TEXT,status TEXT DEFAULT 'Active');
  CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL,updated_by INTEGER,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
  CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY,invoice_no TEXT UNIQUE NOT NULL,control_number TEXT UNIQUE NOT NULL,student_id INTEGER NOT NULL REFERENCES students(id),academic_year TEXT NOT NULL,semester INTEGER NOT NULL,description TEXT NOT NULL,fee_type TEXT NOT NULL,payment_mode TEXT NOT NULL,amount INTEGER NOT NULL,paid INTEGER DEFAULT 0,status TEXT DEFAULT 'Unpaid',created_by INTEGER,created_at TEXT DEFAULT CURRENT_TIMESTAMP,cancelled INTEGER DEFAULT 0,cancel_reason TEXT);
  CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY,transaction_ref TEXT UNIQUE NOT NULL,invoice_id INTEGER NOT NULL REFERENCES invoices(id),control_number TEXT NOT NULL,amount INTEGER NOT NULL,payer TEXT,method TEXT,paid_at TEXT,verified_by TEXT,raw_payload TEXT);
  CREATE TABLE IF NOT EXISTS receipts(id INTEGER PRIMARY KEY,receipt_no TEXT UNIQUE NOT NULL,payment_id INTEGER UNIQUE REFERENCES payments(id),balance_after INTEGER);
  CREATE TABLE IF NOT EXISTS exam_numbers(id INTEGER PRIMARY KEY,student_id INTEGER REFERENCES students(id),academic_year TEXT,semester INTEGER,exam_number TEXT UNIQUE,override_reason TEXT,issued_by INTEGER,UNIQUE(student_id,academic_year,semester));
  CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,student_id INTEGER REFERENCES students(id),request_type TEXT,details TEXT,status TEXT DEFAULT 'Pending',decision TEXT,decided_by INTEGER,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
  CREATE TABLE IF NOT EXISTS audit_logs(id INTEGER PRIMARY KEY,user_id INTEGER,username TEXT,role TEXT,action TEXT,target TEXT,details TEXT,ip TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
  CREATE INDEX IF NOT EXISTS idx_invoice_student ON invoices(student_id);
  CREATE INDEX IF NOT EXISTS idx_payments_invoice ON payments(invoice_id);
  """)
  defaults={"academic_year":"2026/2027","active_semester":"1","school_fee":"150000","annual_tuition":"1000000","nmb_mode":"sandbox","nmb_callback_url":"/api/nmb/callback"}
  for k,v in defaults.items(): d.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)",(k,v))
