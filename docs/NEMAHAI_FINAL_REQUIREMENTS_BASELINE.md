# NEMAHAI CMIS — Final Requirements Baseline

**Status:** Project baseline supplied by the project owner; implementation and institutional validation are tracked separately.
**Deployment target:** On-premises Ubuntu server at the college. No mandatory public cloud hosting.

## 1. Deployment and operating model
- Run CMIS on a dedicated Ubuntu PC/server inside the college network.
- Core local workflows remain available without internet.
- Bank payment initiation, callbacks and remote verification require internet.
- Provide Settings forms for Merchant ID, API Key, API Secret, Base URL, Callback URL and Account; no source-code editing by administrators.
- Encrypt secrets at rest, mask them in the UI, exclude them from logs and never commit them to Git.
- Integration status must distinguish Not Configured, Sandbox, Pending Verification, Live and Error.
- Enable live payments only after obtaining and testing the bank's official API contract, credentials, authentication/signature rules and callback requirements.

## 2. Users, roles and access
- Support Owner/Admin, Lecturer, Secretary, Accountant, Examination Officer, Student and institution-defined roles.
- Owner/Admin has institution-wide oversight subject to audit and security controls.
- Lecturers access only assigned teaching groups/modules and permitted assessment tasks.
- Secretary, Accountant and Examination Officer receive separate permissions.
- Students access only their own profile, fee ledger, results and permitted requests.
- Roles and permissions are data-driven and can be added through Settings.
- Role/permission changes are additive and preserve historical records. Do not use destructive DROP/recreate migrations for role configuration.
- Enforce permissions server-side, not only by hiding menu items.

## 3. Course catalogue and fees
- Each programme/course has its own fee structure.
- Admin configures course name/code, annual fee, number of instalments, admission fee, school fee, tuition fee and effective academic year.
- Example values supplied (Admission TZS 170,000; School Fee TZS 300,000; Tuition TZS 1,400,000; total TZS 1,870,000) are examples only, not global defaults.
- Other-fee catalogue is configurable: Transcript, Result Report, Graduation, Replacement ID, SUPP and CARRY.
- Preserve fee definitions and historical fee snapshots used by invoices. Editing a current fee must not rewrite an old invoice.
- Each admitted student links to a programme and applicable fee schedule.

## 4. Student identity and admission
- Generate the permanent institutional Student ID only after admission is approved.
- Student ID is unique and remains unchanged throughout study.
- Support configurable ID format, proposed example CHUO/YYYY/COURSE/NNN.
- Keep the NACTVET number separate; it must never replace or equal the institutional Student ID.
- Prevent duplicate identities using multiple identity attributes and a review workflow; do not silently merge student records.

## 5. Bank routing and payment ledger
- NMB is the designated route for admission, school and tuition fees.
- CRDB is the designated route for other fees/contributions: Transcript, Result Report, Graduation, Replacement ID, SUPP and CARRY.
- Keep each bank's configuration separate: Merchant ID, API Key, API Secret, Base URL, Callback URL and Account.
- Create a payment request/control number using the bank assigned to the fee category.
- Support instalment/partial payments where policy allows. A control number remains payable until its invoice is fully settled or expires/cancels under an explicit policy.
- Maintain an immutable transaction ledger with bank reference, control number, amount, payer, timestamp, verification source and receipt.
- Enforce idempotency: repeated bank callbacks/transaction references must not create duplicate payments.
- Never treat a locally generated number as a real bank control number. Sandbox identifiers must be visibly marked sandbox.
- Reconcile callback amount, currency, account, invoice and bank signatures before posting payment.

## 6. CA and UE eligibility rules
Eligibility is percentage-based on the student's applicable course fee, not a fixed TZS threshold.

### Semester 1
- CA Number: issue when eligible course-fee payments reach at least 50% of the applicable course fee.
- UE Number: issue when eligible payments reach at least 56% of the applicable course fee.
- CA and UE numbers are semester-specific.

### Semester 2
- CA Number: issue when the student has paid at least half of the outstanding course-fee balance carried into the semester, using the approved fee-ledger calculation.
- UE Number: issue only when the applicable outstanding course-fee balance is zero (100% settled).

### General controls
- Define which fee components count toward the course-fee percentage. Other fees (graduation, transcript, SUPP and CARRY) must not accidentally increase tuition eligibility.
- Calculate from verified ledger entries, refunds, reversals and approved adjustments, not user-entered totals.
- Store policy version and eligibility calculation snapshot for auditability.
- Student ID remains permanent; CA and UE numbers change by semester.
- Block exam access when ineligible unless an authorised SPECIAL approval is active.

## 7. SPECIAL / postponement approval
- Student may submit a SPECIAL/postponement request when unable to meet the normal UE threshold.
- An authorised Accountant or Examination Officer reviews the request.
- Approval requires reason, approver identity, timestamp, academic year, semester and expiry/scope.
- Approved SPECIAL permits the student to sit the specified examination without falsely marking the account fully paid.
- Denied, pending, expired and revoked states remain visible in history/audit.
- SPECIAL never erases debt or bypasses the payment ledger.

## 8. SUPP and CARRY
- Student who fails an examination may request SUPP for the relevant module.
- SUPP fee is configured in the other-fee catalogue and routed through CRDB.
- A failed SUPP may create a CARRY requirement for the relevant module.
- CARRY fee is separately configured and paid through CRDB.
- Once approved and paid, student is registered to repeat the relevant module in the next permitted semester.
- Preserve complete attempt, result, request, payment and approval history. Do not overwrite earlier attempts.

## 9. Security and audit
- Student login uses institution-approved username/identity plus password.
- Staff login requires password plus a second factor. WhatsApp delivery requires an approved provider/API; provide recovery codes or an alternative secure factor.
- Owner/Admin authentication should use WebAuthn passkeys with device biometrics where supported. Biometrics are verified by the device/platform; server must not collect or store face/fingerprint images.
- Enforce strong passwords: minimum 8 characters with uppercase, lowercase, number and symbol. Use Argon2id or bcrypt.
- Password rotation every three months is a supplied policy requirement; implement reminders and controlled reset/change workflows.
- After three consecutive failed login attempts, lock account for 30 minutes and notify authorised administrators. Apply rate limits and audit the event.
- Record login, logout, create, update, approval, payment, reversal, permission and configuration actions in append-only audit logs.
- Use HTTPS for browser traffic. For local network deployment, install a trusted certificate and document renewal.
- Restrict secrets and sensitive student data by role. Never expose one student's financial details to another student.

## 10. Dashboards and reporting
### Student dashboard
Show the student's own programme, applicable fee, verified amount paid, remaining debt, current semester, CA status/number, UE status/number, SPECIAL status and SUPP/CARRY obligations.

### Admin/Owner dashboard
Show authorised institution-wide student, payment, debt and programme summaries, filtered by programme, academic year, semester and payment route. Provide traceable drill-down to source records and audit history.

## 11. Backup, migrations and recovery
- Take an automated, verified backup before every database migration or update that changes persistent data.
- Use additive, versioned migrations; preserve existing records and IDs.
- Never use destructive DROP/recreate changes as a routine update strategy.
- Schedule daily backups and retain multiple restore points.
- Keep at least one backup copy on a separate physical device from the Ubuntu server.
- Test restoration regularly; a backup is not verified until a restore test succeeds.
- Document recovery steps, backup location, retention and responsible administrator.

## 12. Implementation acceptance gates
A feature is complete only when:
1. It has database constraints and server-side permission checks.
2. It has automated tests for normal, denied, boundary and duplicate/replay cases.
3. Existing database migration and recovery behaviour are verified.
4. The UI clearly distinguishes sandbox from live bank integration.
5. Relevant audit events are written.
6. CI passes on the main branch.
7. The feature is tested in the local Ubuntu deployment model.

## 13. Dependencies and decisions to validate
- Obtain official NMB and CRDB API documentation, sandbox access, credentials, callback signature specifications, control-number lifecycle rules and reconciliation requirements.
- Confirm official college name/code for generated Student IDs.
- Confirm exact percentage base (annual total, tuition only or another approved course-fee subtotal).
- Confirm Semester 2 calculation when there is carry-forward debt, scholarships, HESLB sponsorship, refunds or approved discounts.
- Confirm who can grant SPECIAL and whether a second approver is required.
- Confirm WhatsApp OTP provider and account recovery policy.
- Confirm academic policy for SUPP, failed SUPP, CARRY and module repeat.
- Confirm official programmes, campuses, departments and academic calendar before activating proposed structures.

**Implementation note:** This document records the supplied target requirements. It does not claim these features are already implemented or that bank connections are live.
