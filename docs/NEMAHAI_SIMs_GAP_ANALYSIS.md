# NEMAHAI SIMS — Repository Gap Analysis

**Assessment date:** 22 December 2026  
**Repository:** `U77Y/NEMAHAI`  
**Branch assessed:** `main`  
**Assessed HEAD:** `c4faefa2c90936c9701c54abffd80a63d7d812d7`  
**Scope:** Compare the current repository implementation against the NEMAHAI SIMS Master Requirements baseline.

## 1. Executive assessment

The repository is an operational Flask/SQLite prototype, not yet a complete institutional SIMS. It has a working foundation for authentication, student records, invoices, sandbox payment simulation, exam-slip eligibility, basic reporting, department catalogue, staff registration and initial role tables.

The latest GitHub Actions run (#15) for the assessed HEAD completed successfully. Its test job ran `python -m unittest discover -s tests -v`. This verifies the current smoke-test suite only; it does not establish production readiness or verify every business requirement.

**Architecture decision:** Do not rewrite the application or replace its database during this assessment. Preserve the current Flask implementation and existing data while preparing an evidence-based, staged architecture and migration decision. PostgreSQL adoption requires a separately tested migration plan.

## 2. Verified repository baseline

| Area | Verified state |
|---|---|
| Application | Flask application in `app.py` |
| Database | SQLite, configured through `NEMAHAI_DB` |
| Data model | `models.py`; additive migration for user department/staff columns |
| UI | Server-rendered HTML templates, CSS and JavaScript |
| Authentication | Username/password; Werkzeug password hashing |
| Sessions | HTTP-only and SameSite=Lax cookie settings; 8-hour permanent session lifetime |
| User administration | Create users and assign role/department/staff/student links |
| Departments | Proposed/Active/Inactive department catalogue |
| Staff | Staff and lecturer profile registration, optional linked login |
| Finance | Invoice creation, local simulated control numbers, sandbox payment and receipts |
| Exam eligibility | Existing fee/debt eligibility function and exam-number/exam-slip route |
| Audit | Audit event table and application-level inserts |
| CI | GitHub Actions workflow runs unittest smoke tests on pushes and pull requests |
| Branches | Only `main` was returned by the branch listing; no new branch was created |

## 3. Requirements coverage matrix

Status meanings:
- **PARTIAL:** A limited implementation exists; it does not satisfy the complete requirement.
- **MISSING:** No implementation was found in the assessed source tree.
- **FOUNDATION:** Database or structural groundwork exists, but the end-to-end feature is not implemented.
- **VERIFY:** Requires institutional policy, provider credentials, or operational testing before acceptance.

| Requirement | Status | Evidence / gap |
|---|---|---|
| User login and logout | PARTIAL | Username/password login exists. Login by Registration Number/PF Number is not implemented. |
| Secure password hashing | PARTIAL | Werkzeug password hashing is used. Argon2/bcrypt policy is not explicitly configured or tested. |
| Password expiry and forced change | MISSING | No expiry fields, expiry policy or forced-change workflow found. |
| Role-based access control | PARTIAL | Route decorators compare role-name strings. Database roles/permissions tables exist but are not the central authorization engine. |
| Department-scoped access | PARTIAL | User department and staff references exist; systematic department-level data filtering is not implemented across all routes. |
| Campus-scoped access | MISSING | Staff has a campus text field, but campus entities and tenant/data-scope enforcement are absent. |
| Institution hierarchy | MISSING | Campus, College, Programme and Module entities/workflows are not implemented. Department catalogue alone is insufficient. |
| Academic year/semester | PARTIAL | Settings store academic year and active semester. Full academic-period lifecycle, deadlines and concurrency rules are absent. |
| Admissions workflow | PARTIAL | Student records can be created. Applicant pipeline, admission decisions and full admissions workflow are absent. |
| Student identity and duplicate prevention | PARTIAL | Student ID and NACTVET number are separate unique fields; duplicate detection is a limited name/date-of-birth/phone heuristic and needs stronger identity review. |
| Student registry | PARTIAL | Basic student profile and list exist; transfers, deferment, withdrawal and historical changes are incomplete. |
| Invoice generation | PARTIAL | School Fee, Tuition and other basic invoice paths exist; full configurable invoice catalogue and approval controls are incomplete. |
| GePG control numbers | MISSING | Control numbers are generated locally for the prototype. No verified GePG connection exists. |
| Payment reconciliation | PARTIAL | Sandbox callback and local payment/receipt records exist. No live bank/GePG signature verification or reconciliation import is implemented. |
| 50-30-20 fee policy | PARTIAL | Tuition invoice amount uses semester percentages in code. The policy is not a complete configurable fee schedule and needs approved institutional rules and tests. |
| Carry-forward debt | PARTIAL | Invoice balances and total debt can be calculated. Formal debt carry-forward allocation, history and adjustment workflow are not complete. |
| HESLB allocations | MISSING | No loan allocation workflow or integration found. |
| NHIF verification | MISSING | No insurance records or provider verification workflow found. |
| Registration eligibility | PARTIAL | Existing eligibility checks payments against a configured school fee and outstanding invoice debt. It does not implement the complete approved gate involving HESLB, NHIF and configurable tuition thresholds. |
| Course/module catalogue | MISSING | No programme-module catalogue or prerequisite model found. |
| Course registration | MISSING | No student module selection, add/drop, prerequisite validation or deadline enforcement found. |
| Lecturer allocation | PARTIAL | Staff/lecturer profile and login linkage exist; module allocation is absent. |
| CA/SE/Supp/Carry/Special marks | MISSING | No assessment entry or marks submission workflow found. |
| HoD/Senate results approval | MISSING | No staged results approval or Senate publication workflow found. |
| GPA and academic progression | MISSING | No results calculation engine or grading configuration found. |
| Transcripts and QR verification | MISSING | No transcript generation or QR verification workflow found. |
| Examination timetable | MISSING | No examination scheduling module found. |
| Exam slip | PARTIAL | Exam slip and exam number issuance exist, but eligibility policy is not yet the complete institutional rule set. |
| Student requests | PARTIAL | Basic request submission/list exists; role-specific approval, decision history and wider request types are incomplete. |
| Dean/student welfare | MISSING | No accommodation or welfare case-management module found. |
| Health services | MISSING | No student health/insurance workflow found. |
| Library | MISSING | No borrowing, returns, fines or library clearance module found. |
| HR | PARTIAL | Staff registration exists; full employment lifecycle, leave, contracts and HR reporting are absent. |
| Procurement and stores | MISSING | No purchase requisition, approvals, suppliers, stock ledger or inventory module found. |
| News and announcements | MISSING | No CMS/news workflow or PDF/ZIP attachment management found. |
| Management reporting | PARTIAL | Basic finance/student report routes exist; institutional dashboards and complete report catalogue are absent. |
| Audit history | PARTIAL | Application-level audit inserts exist. Append-only enforcement, tamper protection, comprehensive event coverage and audit retention controls are absent. |
| CSRF protection | MISSING | No CSRF middleware/token implementation was found in the inspected application and requirements. |
| Upload security | MISSING | No controlled document upload subsystem found. |
| Automated backup/restore | MISSING | No scheduled backup, off-site copy or tested restore workflow found. |
| PostgreSQL and Redis | MISSING | Current runtime uses SQLite; Redis is not configured. |
| Production deployment controls | MISSING | No verified Nginx/Gunicorn deployment, TLS, monitoring, recovery or load-test evidence found. |
| Automated tests | PARTIAL | Eight smoke tests are represented in the current test suite; broad module, security, concurrency and browser tests remain outstanding. |

## 4. High-priority risks

### P0 — Address before exposing the system to real institutional users

1. **CSRF protection:** State-changing form routes currently lack a verified CSRF token mechanism.
2. **Demo credentials:** README documents demo accounts using password `123456`. These must never be used in production; demo seeding must be controlled and disabled for production.
3. **Secret management:** The application can generate a random secret key when `SECRET_KEY` is absent. Production must require a stable, securely provisioned secret.
4. **Authorization consistency:** Route authorization relies on role-name checks rather than a complete, centrally enforced permission policy. The roles/permissions tables must not be mistaken for fully operational dynamic RBAC.
5. **Financial integrity:** Sandbox callbacks are not live payment verification. Never accept sandbox transactions as real funds.
6. **Audit integrity:** Critical financial and academic audit records need append-only/tamper-evident protection and complete transaction coverage.
7. **Student data isolation:** Verify every student-facing query and every staff data route for ownership, department and campus scope.

### P1 — Required for core SIMS functionality

1. Institution structure and academic calendar.
2. Admissions and robust identity/duplicate checks.
3. Configurable fee rules, payment allocations and debt carry-forward.
4. Registration eligibility policy engine.
5. Course catalogue and course registration.
6. Lecturer allocation, assessment entry and marks approval.
7. Results calculation, Senate workflow and publication.

### P2 — Institution-wide operations and integrations

1. HESLB and NHIF records/integrations.
2. Student welfare, accommodation and library.
3. HR, procurement and stores.
4. News, announcements and secure attachments.
5. GePG and other officially authorized integrations.
6. Institutional reports, transcripts and graduation clearance.

### P3 — Production scale and operational assurance

1. PostgreSQL migration with data reconciliation.
2. Redis/background jobs where justified by measured workload.
3. Nginx and production application server.
4. HTTPS, monitoring, alerting and operational logging.
5. Backup retention, off-site storage and restore drills.
6. Security review, concurrency/load testing and user acceptance testing.

## 5. Code-level observations requiring follow-up

- The `roles()` decorator authorizes by the single role string in the session. It does not query `user_roles` and `role_permissions` to enforce permission codes.
- The current seeded roles do not yet cover every operational role in the SIMS requirements. In particular, dedicated Loan Officer and Health/NHIF Officer role definitions/workflows need confirmation and implementation.
- The current `eligibility()` calculation compares payments with the configured school fee and also checks outstanding invoice debt. It does not yet evaluate the full approved policy for tuition percentage, HESLB allocation and NHIF status.
- Local invoice control numbers are random simulation values, not official GePG control numbers.
- Student duplicate detection uses a limited combination of names, date of birth and phone. It is not sufficient as the only identity-resolution control.
- The audit table has no database-level append-only guarantee in the inspected schema.
- The current test suite verifies important smoke workflows and a legacy schema migration, but it does not yet verify all five mandatory institutional business rules end to end.
- The current `README.md` correctly identifies several unfinished areas; it should be kept synchronized as modules are implemented.

## 6. Recommended implementation sequence

| Priority | Work package | Exit evidence |
|---|---|---|
| 0 | Security baseline: CSRF, secret configuration, demo-data safeguards, session controls and authorization review | Security tests pass; production configuration fails closed |
| 1 | Dynamic RBAC and account lifecycle | Permission matrix tests across all roles; account activation/deactivation and password reset audit |
| 2 | Institution hierarchy and academic calendar | Validated campus/department/programme/module model and period rules |
| 3 | Admissions and Student Registry hardening | Identity/duplicate tests, student lifecycle and preserved history |
| 4 | Finance ledger and configurable eligibility policy | Payment allocation, debt carry-forward, 50-30-20 and eligibility regression tests |
| 5 | Course registration | Prerequisite, deadline and student eligibility tests |
| 6 | Examination and results engine | Marks workflow, approval stages, GPA formula tests and publication controls |
| 7 | Student services and library | Department workflows and clearance tests |
| 8 | HR, procurement, stores and CMS | Role-scoped operational tests and attachment security |
| 9 | Reports and external integrations | Reconciled reports and verified provider sandbox/production contracts |
| 10 | Production migration and deployment | PostgreSQL migration reconciliation, backup restore, security and load-test evidence |

## 7. Mandatory regression tests

Do not mark a release complete until automated tests verify:

1. NEMAHAI Student ID is distinct from NACTVET Number.
2. Fee and examination-number eligibility follows the approved policy.
3. Exam slips are printable only after the approved full-limit condition.
4. Outstanding debt carries forward and previous financial history remains intact.
5. Duplicate-person registration cannot be bypassed by changing identity fields.
6. The approved 50-30-20 payment schedule is enforced for the correct academic period.
7. Unauthorized roles cannot access or mutate restricted student, finance, examination or staff records.

## 8. Repository and change-control decision

- Continue directly on `main`, as instructed.
- Do not create a branch or pull request for this work.
- Do not delete or reset `nemahai.db`.
- Do not perform a framework rewrite during gap analysis.
- Every database change must be additive or have a documented, tested migration and rollback/backup plan.
- Every feature must include automated tests and be verified before it is marked complete.
- Keep external integrations in simulation until official provider access and contracts are supplied.

## 9. Assessment conclusion

The existing repository is a useful prototype foundation with passing smoke tests. It is **not yet a complete SIMS and is not production-ready**.

The safest next engineering task is the P0 security and authorization baseline, followed by completion of centrally enforced RBAC. Academic and finance modules should then be developed against institution-approved rules, with regression tests protecting existing student and financial records.

**No implementation feature is marked complete by this assessment unless its acceptance evidence is available.**
