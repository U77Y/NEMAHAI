import os, sqlite3
from pathlib import Path
DB_PATH=os.environ.get("NEMAHAI_DB",str(Path(__file__).with_name("nemahai.db")))
def connect():
 d=sqlite3.connect(DB_PATH); d.row_factory=sqlite3.Row; d.execute("PRAGMA foreign_keys=ON"); return d
def init_db():
 with connect() as d:
  d.executescript("""
  CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,role TEXT NOT NULL,student_id INTEGER,active INTEGER DEFAULT 1,department_id INTEGER,staff_id INTEGER);
  CREATE TABLE IF NOT EXISTS departments(id INTEGER PRIMARY KEY,code TEXT UNIQUE NOT NULL,name TEXT NOT NULL,description TEXT,status TEXT DEFAULT 'Proposed',created_at TEXT DEFAULT CURRENT_TIMESTAMP);
  CREATE TABLE IF NOT EXISTS staff_profiles(id INTEGER PRIMARY KEY,staff_no TEXT UNIQUE NOT NULL,first_name TEXT NOT NULL,middle_name TEXT,last_name TEXT NOT NULL,email TEXT,phone TEXT,department_id INTEGER REFERENCES departments(id),position TEXT NOT NULL,qualification TEXT,employment_status TEXT DEFAULT 'Active',campus TEXT,hire_date TEXT,user_id INTEGER UNIQUE REFERENCES users(id),created_at TEXT DEFAULT CURRENT_TIMESTAMP);
  CREATE TABLE IF NOT EXISTS roles(id INTEGER PRIMARY KEY,code TEXT UNIQUE NOT NULL,name TEXT UNIQUE NOT NULL,description TEXT);
  CREATE TABLE IF NOT EXISTS permissions(id INTEGER PRIMARY KEY,code TEXT UNIQUE NOT NULL,description TEXT NOT NULL);
  CREATE TABLE IF NOT EXISTS role_permissions(role_id INTEGER NOT NULL REFERENCES roles(id),permission_id INTEGER NOT NULL REFERENCES permissions(id),PRIMARY KEY(role_id,permission_id));
  CREATE TABLE IF NOT EXISTS user_roles(user_id INTEGER NOT NULL REFERENCES users(id),role_id INTEGER NOT NULL REFERENCES roles(id),PRIMARY KEY(user_id,role_id));
  CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY,student_id TEXT UNIQUE NOT NULL,nactvet_number TEXT UNIQUE,first_name TEXT NOT NULL,middle_name TEXT,last_name TEXT NOT NULL,dob TEXT,phone TEXT,email TEXT,programme TEXT NOT NULL,study_year INTEGER DEFAULT 1,semester INTEGER DEFAULT 1,category TEXT DEFAULT 'Private',gender TEXT,address TEXT,guardian TEXT,admission_date TEXT,status TEXT DEFAULT 'Active');
  CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL,updated_by INTEGER,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
  CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY,invoice_no TEXT UNIQUE NOT NULL,control_number TEXT UNIQUE NOT NULL,student_id INTEGER NOT NULL REFERENCES students(id),academic_year TEXT NOT NULL,semester INTEGER NOT NULL,description TEXT NOT NULL,fee_type TEXT NOT NULL,payment_mode TEXT NOT NULL,amount INTEGER NOT NULL,paid INTEGER DEFAULT 0,status TEXT DEFAULT 'Unpaid',created_by INTEGER,created_at TEXT DEFAULT CURRENT_TIMESTAMP,cancelled INTEGER DEFAULT 0,cancel_reason TEXT);
  CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY,transaction_ref TEXT UNIQUE NOT NULL,invoice_id INTEGER NOT NULL REFERENCES invoices(id),control_number TEXT NOT NULL,amount INTEGER NOT NULL,payer TEXT,method TEXT,paid_at TEXT,verified_by TEXT,raw_payload TEXT);
  CREATE TABLE IF NOT EXISTS receipts(id INTEGER PRIMARY KEY,receipt_no TEXT UNIQUE NOT NULL,payment_id INTEGER UNIQUE REFERENCES payments(id),balance_after INTEGER);
  CREATE TABLE IF NOT EXISTS exam_numbers(id INTEGER PRIMARY KEY,student_id INTEGER REFERENCES students(id),academic_year TEXT,semester INTEGER,exam_number TEXT UNIQUE,override_reason TEXT,issued_by INTEGER,UNIQUE(student_id,academic_year,semester));
  CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,student_id INTEGER REFERENCES students(id),request_type TEXT,details TEXT,status TEXT DEFAULT 'Pending',decision TEXT,decided_by INTEGER,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
  CREATE TABLE IF NOT EXISTS audit_logs(id INTEGER PRIMARY KEY,user_id INTEGER,username TEXT,role TEXT,action TEXT,target TEXT,details TEXT,ip TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
  CREATE INDEX IF NOT EXISTS idx_invoice_student ON invoices(student_id);
  CREATE INDEX IF NOT EXISTS idx_staff_department ON staff_profiles(department_id);
  CREATE INDEX IF NOT EXISTS idx_payments_invoice ON payments(invoice_id);
  """)
  # Safe additive migrations for databases created by earlier NEMAHAI versions.
  user_columns={r["name"] for r in d.execute("PRAGMA table_info(users)").fetchall()}
  for col,definition in [("department_id","INTEGER"),("staff_id","INTEGER")]:
   if col not in user_columns: d.execute(f"ALTER TABLE users ADD COLUMN {col} {definition}")
  d.execute("CREATE INDEX IF NOT EXISTS idx_users_department ON users(department_id)")
  departments=[
   ("ADM","Administration / Principal's Office"),("REG","Admissions & Student Registry"),
   ("FIN","Finance & Accounting"),("HR","Human Resources"),("ACA","Academic Affairs"),
   ("EXM","Examinations"),("PRC","Procurement"),("STO","Stores"),("LIB","Library"),
   ("WEL","Student Welfare"),("ICT","ICT / System Support"),("QA","Quality Assurance")
  ]
  for code,name in departments:
   d.execute("INSERT OR IGNORE INTO departments(code,name,status) VALUES(?,?,'Proposed')",(code,name))
  role_defs=[
   ("SUPER_ADMIN","Super Admin","Platform-level technical administrator"),
   ("OWNER","Institution Owner","Institutional governance and approved oversight"),
   ("SYS_ADMIN","System Administrator","Institution user and configuration administration"),
   ("ADMIN","Administration Officer","Assigned administration workflows"),
   ("HOD","Department HOD","Department-scoped oversight"),
   ("REG","Admissions / Registrar","Admissions and student registry"),
   ("FIN","Finance Accountant","Finance operations"),
   ("ACA","Academic Officer","Academic administration"),
   ("EXM","Examination Officer","Examination operations"),
   ("LECT","Lecturer","Assigned teaching and academic records"),
   ("HR","HR Officer","Staff administration"),
   ("PRC","Procurement Officer","Procurement workflows"),
   ("STO","Stores Officer","Inventory and stores"),
   ("LIB","Library Officer","Library operations"),
   ("WEL","Student Welfare Officer","Student welfare"),
   ("ICT","ICT Officer","Technical support"),
   ("QA","Quality Assurance Officer","Quality assurance"),
   ("STUDENT","Student","Own student portal records"),
   ("Developer","Developer compatibility role","Legacy technical role"),
   ("Finance","Finance compatibility role","Legacy finance role"),
   ("Academic","Academic compatibility role","Legacy academic role")
  ]
  for code,name,desc in role_defs:
   d.execute("INSERT OR IGNORE INTO roles(code,name,description) VALUES(?,?,?)",(code,name,desc))
  permission_defs=[
   ("users.manage","Create and manage user accounts"),("roles.assign","Assign approved roles"),
   ("departments.manage","Manage department catalogue"),("staff.manage","Register and manage staff"),
   ("students.manage","Manage student registry"),("finance.manage","Manage finance records"),
   ("academic.manage","Manage academic records"),("exams.manage","Manage examinations"),
   ("reports.view","View permitted reports"),("audit.view","View audit events"),
   ("system.configure","Configure system integrations")
  ]
  for code,desc in permission_defs:
   d.execute("INSERT OR IGNORE INTO permissions(code,description) VALUES(?,?)",(code,desc))
  grants={
   "SUPER_ADMIN":["users.manage","roles.assign","departments.manage","staff.manage","students.manage","finance.manage","academic.manage","exams.manage","reports.view","audit.view","system.configure"],
   "OWNER":["users.manage","departments.manage","reports.view","audit.view"],
   "SYS_ADMIN":["users.manage","roles.assign","departments.manage","staff.manage","audit.view"],
   "REG":["students.manage"],"FIN":["finance.manage","reports.view"],"ACA":["academic.manage"],
   "EXM":["exams.manage","reports.view"],"LECT":["academic.manage"],"HR":["staff.manage"],
   "PRC":[],"STO":[],"LIB":[],"WEL":[],"ICT":["system.configure"],"QA":["reports.view"],
   "STUDENT":[],"Developer":["system.configure","audit.view","reports.view"],
   "Finance":["finance.manage","reports.view"],"Academic":["academic.manage"]
  }
  for role_code,codes in grants.items():
   role_row=d.execute("SELECT id FROM roles WHERE code=?",(role_code,)).fetchone()
   if role_row:
    for perm_code in codes:
     perm_row=d.execute("SELECT id FROM permissions WHERE code=?",(perm_code,)).fetchone()
     if perm_row: d.execute("INSERT OR IGNORE INTO role_permissions(role_id,permission_id) VALUES(?,?)",(role_row["id"],perm_row["id"]))
  # Synchronize legacy role columns into the authoritative user-role mapping.
  for user in d.execute("SELECT id,role FROM users").fetchall():
   role_row=d.execute("SELECT id FROM roles WHERE name=? OR code=?",(user["role"],user["role"])).fetchone()
   if role_row:
    d.execute("INSERT OR IGNORE INTO user_roles(user_id,role_id) VALUES(?,?)",(user["id"],role_row["id"]))
  # Protect audit history against application-level UPDATE and DELETE operations.
  d.executescript("""
  CREATE TRIGGER IF NOT EXISTS audit_logs_no_update
  BEFORE UPDATE ON audit_logs
  BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
  CREATE TRIGGER IF NOT EXISTS audit_logs_no_delete
  BEFORE DELETE ON audit_logs
  BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
  """)
  # Link every existing account to its database role (legacy role column remains for compatibility).
  for user in d.execute("SELECT id,role FROM users").fetchall():
   role_row=d.execute("SELECT id FROM roles WHERE name=? OR code=?",(user["role"],user["role"])).fetchone()
   if role_row:
    d.execute("INSERT OR IGNORE INTO user_roles(user_id,role_id) VALUES(?,?)",(user["id"],role_row["id"]))
  # Database-level append-only protection for audit events.
  d.executescript("""
  CREATE TRIGGER IF NOT EXISTS audit_logs_no_update
  BEFORE UPDATE ON audit_logs
  BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
  CREATE TRIGGER IF NOT EXISTS audit_logs_no_delete
  BEFORE DELETE ON audit_logs
  BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
  """)
  defaults={"academic_year":"2026/2027","active_semester":"1","school_fee":"150000","annual_tuition":"1000000","nmb_mode":"sandbox","nmb_callback_url":"/api/nmb/callback"}
  for k,v in defaults.items(): d.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)",(k,v))
