"""Versioned, Exam-Officer-managed examination rules and deterministic evaluation."""
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import abort, flash, redirect, render_template, request, session, url_for
from app import app, audit, connect, roles, permissions_required

RULES_SCHEMA_VERSION = 1


def ensure_exam_rules_schema():
    db_path = Path(os.environ.get("NEMAHAI_DB", str(Path(__file__).with_name("nemahai.db"))))
    if db_path.exists() and db_path.stat().st_size:
        probe = sqlite3.connect(str(db_path))
        try:
            exists = probe.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchone()
            applied = probe.execute(
                "SELECT 1 FROM schema_migrations WHERE version=?",
                (RULES_SCHEMA_VERSION + 100,)
            ).fetchone() if exists else None
        finally:
            probe.close()
        if not applied:
            backup_dir = Path(os.environ.get("NEMAHAI_BACKUP_DIR", str(db_path) + ".backups"))
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_path = backup_dir / f"pre-exam-rules-v{RULES_SCHEMA_VERSION}-{stamp}.sqlite3"
            source = sqlite3.connect(str(db_path))
            destination = sqlite3.connect(str(backup_path))
            try:
                source.backup(destination)
                check = destination.execute("PRAGMA integrity_check").fetchone()[0]
                if check != "ok":
                    raise RuntimeError(f"Exam rules backup integrity check failed: {check}")
            finally:
                destination.close()
                source.close()
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY, name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS examination_rule_versions (
            id INTEGER PRIMARY KEY,
            version INTEGER NOT NULL UNIQUE CHECK(version > 0),
            config_json TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 0 CHECK(active IN (0,1)),
            created_by INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            change_note TEXT NOT NULL DEFAULT ''
        )""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_exam_rules
            ON examination_rule_versions(active) WHERE active=1""")
        db.execute(
            "INSERT OR IGNORE INTO schema_migrations(version,name) VALUES(?,?)",
            (RULES_SCHEMA_VERSION + 100, "versioned examination rules")
        )


def validate_rules(config):
    if not isinstance(config, dict):
        raise ValueError("Rules lazima ziwe JSON object.")
    grades = config.get("grades")
    if not isinstance(grades, list) or not grades:
        raise ValueError("Weka grading scale yenye angalau grade moja.")
    normalized = []
    for item in grades:
        if not isinstance(item, dict):
            raise ValueError("Kila grade iwe object.")
        name = str(item.get("grade", "")).strip()
        try:
            low, high, points = float(item["min"]), float(item["max"]), float(item["points"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Kila grade inahitaji min, max na points za namba.")
        if not name or not (0 <= low <= high <= 100) or not (0 <= points <= 5):
            raise ValueError("Grade, range 0–100 na points 0–5 hazijakaa sawa.")
        normalized.append({"grade": name, "min": low, "max": high, "points": points})
    normalized.sort(key=lambda x: x["min"])
    if normalized[0]["min"] != 0 or normalized[-1]["max"] != 100:
        raise ValueError("Grading scale lazima ifunike marks zote 0 hadi 100.")
    for previous, current in zip(normalized, normalized[1:]):
        if current["min"] != previous["max"]:
            raise ValueError("Grade ranges lazima ziungane bila overlap au gap; max ya kila range isipokuwa ya mwisho ni exclusive.")
    outcomes = config.get("gpa_outcomes", {})
    try:
        pass_min = float(outcomes["pass_min"])
        supp_min = float(outcomes["supp_min"])
        carry_min = float(outcomes["carry_min"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("Weka pass_min, supp_min na carry_min za GPA.")
    if not (0 <= carry_min < supp_min < pass_min <= 5):
        raise ValueError("GPA thresholds lazima ziwe 0 <= CARRY < SUPP < PASS <= 5.")
    return {
        "grades": normalized,
        "gpa_outcomes": {
            "pass_min": pass_min, "supp_min": supp_min, "carry_min": carry_min
        }
    }


def evaluate_mark(mark, config):
    """Return grade and points using the active institutional grading scale."""
    try:
        score = float(mark)
    except (TypeError, ValueError):
        raise ValueError("Mark lazima iwe namba.")
    if not 0 <= score <= 100:
        raise ValueError("Mark lazima iwe kati ya 0 na 100.")
    rules = validate_rules(config)
    for grade in rules["grades"]:
        is_last = grade is rules["grades"][-1]
        if grade["min"] <= score and (score <= grade["max"] if is_last else score < grade["max"]):
            return {"mark": score, "grade": grade["grade"], "points": grade["points"]}
    raise ValueError("Hakuna grade inayolingana na mark hii.")


def evaluate_gpa(gpa, config):
    """Assign academic outcome automatically from Exam Officer GPA thresholds."""
    try:
        value = float(gpa)
    except (TypeError, ValueError):
        raise ValueError("GPA lazima iwe namba.")
    if not 0 <= value <= 5:
        raise ValueError("GPA lazima iwe kati ya 0 na 5.")
    rules = validate_rules(config)["gpa_outcomes"]
    if value >= rules["pass_min"]:
        status = "PASS"
    elif value >= rules["supp_min"]:
        status = "SUPP"
    elif value >= rules["carry_min"]:
        status = "CARRY"
    else:
        status = "DISCO"
    return {"gpa": value, "status": status}


@app.route("/examinations/rules", methods=["GET", "POST"])
@roles("Examination Officer")
@permissions_required("exams.manage")
def examination_rules():
    ensure_exam_rules_schema()
    with connect() as db:
        active = db.execute(
            "SELECT * FROM examination_rule_versions WHERE active=1"
        ).fetchone()
        if request.method == "POST":
            try:
                submitted = json.loads(request.form.get("config_json", ""))
                config = validate_rules(submitted)
            except (json.JSONDecodeError, ValueError) as exc:
                flash(str(exc), "error")
            else:
                version = db.execute(
                    "SELECT COALESCE(MAX(version),0)+1 n FROM examination_rule_versions"
                ).fetchone()["n"]
                db.execute("UPDATE examination_rule_versions SET active=0 WHERE active=1")
                cur = db.execute(
                    """INSERT INTO examination_rule_versions
                       (version,config_json,active,created_by,change_note)
                       VALUES(?,?,1,?,?)""",
                    (version, json.dumps(config, separators=(",", ":"), sort_keys=True),
                     session["user_id"], request.form.get("change_note", "").strip())
                )
                audit("PUBLISH_EXAM_RULES", f"version-{version}",
                      f"rule_id={cur.lastrowid}; note={request.form.get('change_note','').strip()}",
                      db=db)
                flash(f"Examination rules version {version} imechapishwa. Mfumo utatumia rules hizi automatically.", "success")
                return redirect(url_for("examination_rules"))
        active = db.execute(
            "SELECT * FROM examination_rule_versions WHERE active=1"
        ).fetchone()
        history = db.execute(
            "SELECT version,active,created_at,change_note FROM examination_rule_versions ORDER BY version DESC"
        ).fetchall()
    current_json = json.dumps(json.loads(active["config_json"]), indent=2) if active else ""
    return render_template("examination_rules.html", active=active,
                           current_json=current_json, history=history)


@app.route("/api/examinations/evaluate-mark", methods=["POST"])
@roles("Examination Officer", "Lecturer")
def api_evaluate_mark():
    # Exam Officers use exams.manage; lecturers use academic.manage.
    with connect() as permission_db:
        granted = permission_db.execute(
            """SELECT DISTINCT p.code FROM user_roles ur
               JOIN role_permissions rp ON rp.role_id=ur.role_id
               JOIN permissions p ON p.id=rp.permission_id
               WHERE ur.user_id=? AND p.code IN ('exams.manage','academic.manage')""",
            (session["user_id"],)
        ).fetchall()
    if not {row["code"] for row in granted}:
        abort(403)
    ensure_exam_rules_schema()
    with connect() as db:
        active = db.execute(
            "SELECT config_json,version FROM examination_rule_versions WHERE active=1"
        ).fetchone()
    if not active:
        return {"ok": False, "error": "Exam Officer hajachapisha examination rules."}, 409
    try:
        result = evaluate_mark(request.get_json(silent=True).get("mark"),
                               json.loads(active["config_json"]))
    except (AttributeError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}, 400
    return {"ok": True, "rules_version": active["version"], **result}
