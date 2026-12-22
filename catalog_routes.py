"""Additive course catalogue and versioned fee schedules for NEMAHAI CMIS."""
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from flask import abort, flash, redirect, render_template, request, session, url_for
from app import app, audit, connect, roles

def ensure_catalog_schema():
    """Create the P1 schema once, backing up the existing SQLite DB first."""
    db_path = Path(os.environ.get("NEMAHAI_DB", str(Path(__file__).with_name("nemahai.db"))))
    version = 1
    if db_path.exists() and db_path.stat().st_size:
        try:
            probe = sqlite3.connect(str(db_path))
            exists = probe.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone()
            applied = probe.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone() if exists else None
            probe.close()
            if applied:
                return
        except sqlite3.Error:
            pass
        backup_dir = Path(os.environ.get("NEMAHAI_BACKUP_DIR", str(db_path) + ".backups"))
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"pre-course-catalog-v{version}-{stamp}.sqlite3"
        source = sqlite3.connect(str(db_path))
        destination = sqlite3.connect(str(backup_path))
        try:
            source.backup(destination)
            result = destination.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise RuntimeError(f"Pre-migration backup integrity check failed: {result}")
        finally:
            destination.close()
            source.close()
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY, name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
            description TEXT, duration_years INTEGER NOT NULL DEFAULT 1 CHECK(duration_years BETWEEN 1 AND 8),
            status TEXT NOT NULL DEFAULT 'Proposed' CHECK(status IN ('Proposed','Active','Inactive')),
            created_by INTEGER, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS course_fee_structures (
            id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES courses(id),
            academic_year TEXT NOT NULL, version INTEGER NOT NULL CHECK(version > 0),
            admission_fee INTEGER NOT NULL DEFAULT 0 CHECK(admission_fee >= 0),
            school_fee INTEGER NOT NULL DEFAULT 0 CHECK(school_fee >= 0),
            tuition_fee INTEGER NOT NULL DEFAULT 0 CHECK(tuition_fee >= 0),
            annual_fee INTEGER NOT NULL CHECK(annual_fee >= 0),
            instalment_count INTEGER NOT NULL CHECK(instalment_count BETWEEN 1 AND 12),
            status TEXT NOT NULL DEFAULT 'Draft' CHECK(status IN ('Draft','Active','Retired')),
            created_by INTEGER, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(course_id, academic_year, version),
            CHECK(annual_fee = admission_fee + school_fee + tuition_fee))""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_fee_schedule
            ON course_fee_structures(course_id, academic_year) WHERE status='Active'""")
        student_columns = {row["name"] for row in db.execute("PRAGMA table_info(students)").fetchall()}
        if "course_id" not in student_columns:
            db.execute("ALTER TABLE students ADD COLUMN course_id INTEGER REFERENCES courses(id)")
        if "fee_structure_id" not in student_columns:
            db.execute("ALTER TABLE students ADD COLUMN fee_structure_id INTEGER REFERENCES course_fee_structures(id)")
        db.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(?,?)",
                   (version, "course catalogue and versioned fee structures"))

@app.route("/admin/courses", methods=["GET", "POST"])
@roles("Super Admin", "Institution Owner", "System Administrator")
def course_management():
    ensure_catalog_schema()
    with connect() as db:
        if request.method == "POST":
            code = request.form.get("code", "").strip().upper()
            name = request.form.get("name", "").strip()
            description = request.form.get("description", "").strip()
            try:
                duration = int(request.form.get("duration_years", "1"))
            except ValueError:
                duration = 0
            if not code or not name or not 1 <= duration <= 8:
                flash("Weka course code, jina na muda halali (mwaka 1–8).", "error")
            else:
                try:
                    db.execute("INSERT INTO courses(code,name,description,duration_years,created_by) VALUES(?,?,?,?,?)",
                               (code, name, description, duration, session["user_id"]))
                    audit("CREATE_COURSE", code, name, db=db)
                    flash("Course imeongezwa kama Proposed. Thibitisha taarifa kabla ya kui-activate.", "success")
                except sqlite3.IntegrityError:
                    flash("Course code tayari ipo au taarifa zinakinzana.", "error")
        courses = db.execute("""
            SELECT c.*,
              (SELECT COUNT(*) FROM course_fee_structures f WHERE f.course_id=c.id) fee_versions,
              (SELECT f.annual_fee FROM course_fee_structures f WHERE f.course_id=c.id AND f.status='Active' ORDER BY f.id DESC LIMIT 1) active_annual_fee,
              (SELECT f.academic_year FROM course_fee_structures f WHERE f.course_id=c.id AND f.status='Active' ORDER BY f.id DESC LIMIT 1) fee_year
            FROM courses c ORDER BY c.name
        """).fetchall()
        fee_rows = db.execute("""
            SELECT f.*, c.code course_code, c.name course_name
            FROM course_fee_structures f JOIN courses c ON c.id=f.course_id ORDER BY f.id DESC
        """).fetchall()
    return render_template("admin_courses.html", courses=courses, fee_rows=fee_rows)

@app.route("/admin/courses/<int:course_id>/fees", methods=["POST"])
@roles("Super Admin", "Institution Owner", "System Administrator")
def create_course_fee_structure(course_id):
    ensure_catalog_schema()
    form = request.form
    year = form.get("academic_year", "").strip()
    try:
        admission = int(form.get("admission_fee", "0"))
        school = int(form.get("school_fee", "0"))
        tuition = int(form.get("tuition_fee", "0"))
        instalments = int(form.get("instalment_count", "1"))
    except ValueError:
        abort(400)
    annual = admission + school + tuition
    if not year or min(admission, school, tuition) < 0 or not 1 <= instalments <= 12 or annual <= 0:
        flash("Hakikisha mwaka, ada zote na idadi ya awamu (1–12) ni sahihi.", "error")
        return redirect(url_for("course_management"))
    with connect() as db:
        course = db.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
        if not course:
            abort(404)
        version = db.execute(
            "SELECT COALESCE(MAX(version),0)+1 next_version FROM course_fee_structures WHERE course_id=? AND academic_year=?",
            (course_id, year)).fetchone()["next_version"]
        status = "Active" if form.get("activate") == "yes" else "Draft"
        if status == "Active":
            db.execute("UPDATE course_fee_structures SET status='Retired' WHERE course_id=? AND academic_year=? AND status='Active'",
                       (course_id, year))
        db.execute("""INSERT INTO course_fee_structures(
            course_id,academic_year,version,admission_fee,school_fee,tuition_fee,
            annual_fee,instalment_count,status,created_by) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (course_id, year, version, admission, school, tuition, annual, instalments, status, session["user_id"]))
        audit("CREATE_COURSE_FEE_VERSION", course["code"],
              f"year={year}; version={version}; annual_fee={annual}; instalments={instalments}; status={status}", db=db)
    flash(f"Fee structure version {version} imehifadhiwa. Jumla: TZS {annual:,}.", "success")
    return redirect(url_for("course_management"))

@app.route("/admin/courses/<int:course_id>/status", methods=["POST"])
@roles("Super Admin", "Institution Owner", "System Administrator")
def update_course_status(course_id):
    ensure_catalog_schema()
    status = request.form.get("status", "")
    if status not in ("Proposed", "Active", "Inactive"):
        abort(400)
    with connect() as db:
        course = db.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
        if not course:
            abort(404)
        if status == "Active" and not db.execute(
            "SELECT 1 FROM course_fee_structures WHERE course_id=? AND status='Active' LIMIT 1", (course_id,)
        ).fetchone():
            flash("Weka na activate fee structure kwanza kabla ya ku-activate course.", "error")
            return redirect(url_for("course_management"))
        db.execute("UPDATE courses SET status=? WHERE id=?", (status, course_id))
        audit("UPDATE_COURSE_STATUS", course["code"], f"{course['status']} -> {status}", db=db)
    flash("Course status updated.", "success")
    return redirect(url_for("course_management"))
