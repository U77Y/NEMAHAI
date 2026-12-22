import json
import os
import tempfile
import unittest
from werkzeug.security import generate_password_hash

os.environ.setdefault("SECRET_KEY", "exam-rules-test-secret")
from app import app, seed
import models
from models import connect
from examination_rules import ensure_exam_rules_schema, evaluate_mark, evaluate_gpa


VALID_RULES = {
    "grades": [
        {"grade": "A", "min": 75, "max": 100, "points": 5},
        {"grade": "B", "min": 60, "max": 75, "points": 4},
        {"grade": "C", "min": 45, "max": 60, "points": 3},
        {"grade": "D", "min": 35, "max": 45, "points": 2},
        {"grade": "F", "min": 0, "max": 35, "points": 0}
    ],
    "gpa_outcomes": {"pass_min": 2.0, "supp_min": 1.5, "carry_min": 1.0}
}


class ExaminationRulesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False)
        self.tmp.close()
        os.environ["NEMAHAI_DB"] = self.tmp.name
        models.DB_PATH = self.tmp.name
        app.config["TESTING"] = True
        app.config["WTF_CSRF_ENABLED"] = False
        seed()
        ensure_exam_rules_schema()
        self.client = app.test_client()
        self._make_user("exam_officer", "Examination Officer")
        self._make_user("lecturer_user", "Lecturer")
        self._make_user("developer_user", "Developer")

    def tearDown(self):
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass

    def _make_user(self, username, role):
        with connect() as db:
            cur = db.execute(
                "INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                (username, generate_password_hash("StrongPass!2026"), role)
            )
            role_row = db.execute(
                "SELECT id FROM roles WHERE name=? OR code=?", (role, role)
            ).fetchone()
            db.execute(
                "INSERT INTO user_roles(user_id,role_id) VALUES(?,?)",
                (cur.lastrowid, role_row["id"])
            )

    def _login(self, username):
        return self.client.post("/login", data={
            "username": username, "password": "StrongPass!2026"
        }, follow_redirects=True)

    def test_mark_and_gpa_are_evaluated_from_configurable_rules(self):
        self.assertEqual(evaluate_mark(80, VALID_RULES)["grade"], "A")
        self.assertEqual(evaluate_mark(62, VALID_RULES)["points"], 4)
        self.assertEqual(evaluate_gpa(2.4, VALID_RULES)["status"], "PASS")
        self.assertEqual(evaluate_gpa(1.7, VALID_RULES)["status"], "SUPP")
        self.assertEqual(evaluate_gpa(1.2, VALID_RULES)["status"], "CARRY")
        self.assertEqual(evaluate_gpa(0.8, VALID_RULES)["status"], "DISCO")

    def test_invalid_grade_overlap_is_rejected(self):
        invalid = json.loads(json.dumps(VALID_RULES))
        invalid["grades"][1]["min"] = 70
        with self.assertRaises(ValueError):
            evaluate_mark(72, invalid)

    def test_exam_officer_can_publish_versioned_rules(self):
        self._login("exam_officer")
        response = self.client.post("/examinations/rules", data={
            "config_json": json.dumps(VALID_RULES),
            "change_note": "Approved institutional grading policy"
        }, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Active version: 1", response.data)
        with connect() as db:
            active = db.execute(
                "SELECT * FROM examination_rule_versions WHERE active=1"
            ).fetchone()
            self.assertEqual(active["version"], 1)
            self.assertEqual(json.loads(active["config_json"])["gpa_outcomes"]["pass_min"], 2.0)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) n FROM audit_logs WHERE action='PUBLISH_EXAM_RULES'"
            ).fetchone()["n"], 1)

    def test_new_publication_archives_previous_version(self):
        self._login("exam_officer")
        for note in ("first policy", "updated policy"):
            response = self.client.post("/examinations/rules", data={
                "config_json": json.dumps(VALID_RULES), "change_note": note
            }, follow_redirects=True)
            self.assertEqual(response.status_code, 200)
        with connect() as db:
            rows = db.execute(
                "SELECT version,active FROM examination_rule_versions ORDER BY version"
            ).fetchall()
            self.assertEqual([(r["version"], r["active"]) for r in rows], [(1, 0), (2, 1)])

    def test_developer_cannot_manage_examination_rules(self):
        self._login("developer_user")
        self.assertEqual(self.client.get("/examinations/rules").status_code, 403)

    def test_lecturer_can_evaluate_mark_but_cannot_publish_rules(self):
        self._login("exam_officer")
        self.client.post("/examinations/rules", data={
            "config_json": json.dumps(VALID_RULES), "change_note": "Initial"
        })
        self._login("lecturer_user")
        response = self.client.post(
            "/api/examinations/evaluate-mark",
            json={"mark": 80}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["grade"], "A")
        self.assertEqual(response.get_json()["rules_version"], 1)
        self.assertEqual(self.client.get("/examinations/rules").status_code, 403)


if __name__ == "__main__":
    unittest.main()
