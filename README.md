# Carepoint Clinic

A browser-based doctor appointment system backed by SQLite. Patients, doctors,
and receptionists have role-specific dashboards. The original command-line app
can still be run with `python main.py`.

## Run the website

Install the requirements and start the local server:

```text
python -m pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) for the public clinic
homepage, or go to `/login` to sign in. The database file
`clinic.db` is created next to `main.py` and is shared with the command-line app.

### First administrator account

Administrator accounts are not available through public registration. On a
new clinic database, create a private one-time setup token in PowerShell, start
the app, and open `/setup-admin`:

```powershell
$env:CLINIC_ADMIN_SETUP_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
python app.py
```

Keep the token private and unset it after creating the administrator. The setup
page closes automatically once an administrator exists.

### Presentation demo

For a presentation, start the app in demo mode from PowerShell:

```powershell
$env:CLINIC_DEMO_MODE = "1"
python app.py
```

Demo mode creates fictional doctor profiles and a fictional receptionist account in
`clinic_demo.db`, separate from `clinic.db`. A banner marks the website as a
demo. Names, photos, qualifications, experience, care areas, schedules, and
fees are fictional and must not be presented as real clinic information. Never
enter real patient information in demo mode. Demo mode does not create sample
patient accounts.

The sample doctor and receptionist accounts cannot sign in. To demonstrate
login and role-specific dashboards, create separate test accounts through
registration. No shared default staff password is created.

To run without sample data, set `$env:CLINIC_DEMO_MODE = "0"` before starting
the app. New installs then have no fictional doctors, patients, or default staff
login. Older sample doctor accounts in `clinic.db` are blocked and removed from
the public directory; sample patient accounts are excluded from reception
workflows. Existing appointment and financial records are preserved.

For production, set a persistent, private `CLINIC_SECRET_KEY`, serve the site
over HTTPS with `CLINIC_HTTPS=1`, configure authorized staff access, and use a
production WSGI server. The development server is intended for local use only.
Clinical records are stored in the local SQLite database, which is not encrypted
at rest by this app. Do not use real patient data without a security and privacy
review, encrypted storage and backups, appropriate retention controls, and
jurisdiction-specific compliance review.

## Website features

- Public CarePoint landing page with responsive navigation, service, clinic,
  doctor, testimonial, appointment, and contact sections. Fictional fallback
  doctors, testimonials, photos, and the contact details from the reference
  mockup are labeled as examples and must be replaced with verified information.
  The homepage groups profiles into six common specialties and fills each group
  to two profiles with homepage-only fictional examples when needed; these
  examples are not inserted into clinic data.
  Doctor cards include portraits where available, a neutral placeholder when a
  real clinic portrait is missing, qualifications, experience, consultation fees,
  care areas, weekly clinic hours, and breaks; fictional profiles are not bookable.
  The contact form validates fields in the browser but does not send or store
  messages; no contact or map service is configured.
- Patient, doctor, and receptionist signup and login.
- Patient contact profiles store a phone number. Patient signup does not ask
  for medical history or diagnoses.
- Treating doctors can enter visit notes, prescription text, lab orders, and
  follow-up dates against their own appointments. Patients can view and print
  their own records; reception staff cannot access clinical records.
- Prescription and lab records are clinician-entered and printable only. They
  are not electronically transmitted to pharmacies or laboratories, and the
  app does not generate diagnoses or treatment recommendations.
- Patient booking and appointment history; cancelled and no-show records remain
  in the database.
- Patient dashboards show upcoming-appointment reminders. No email or SMS is
  sent.
- Doctor schedules, recurring breaks, days off, appointments, and no-show
  management.
- Receptionist walk-in bookings for registered patients, appointment rescheduling/cancellation,
  no-show updates, patient contact maintenance, and doctor block/unblock
  controls.
- Reception can check in today's scheduled patients, issue daily queue tokens,
  and track waiting, called, completed, or skipped visits.
- Patients and reception can view and print appointment invoices; the invoice
  shows the clinic's manual ledger entries and is not a payment-provider receipt.
- A separately bootstrapped administrator dashboard summarizes monthly
  appointments, provider workload, queue activity, financial totals, and staff
  access controls.
- Doctors can block and unblock receptionist accounts.
- Public doctor directory with weekly timetables and date-specific open windows,
  including breaks, blocked doctors, days off, and existing bookings. Only
  completed doctor profiles are listed.
- Doctor profiles with qualifications, experience, provider-listed care areas,
  optional Unsplash portraits, schedules, and PKR fees. Incomplete profiles
  stay out of the public directory until completed.
- Appointment fees are snapshotted at booking. Reception staff can record
  partial/full payments, refunds for cancelled visits, and clinic expenses;
  daily/monthly reports include receipts, CSV export, outstanding balances,
  and the ledger-based operating balance.
- Financial entries are append-only and role-restricted to receptionist
  accounts. Historical appointments are preserved when an incomplete doctor
  profile is archived from booking.
- Same-day availability hides past start times; closed days and missing schedules
  are shown instead of being presented as bookable.
- Appointments require an available doctor schedule; overlapping bookings are
  rejected. Cancellation requires at least two hours' notice.
- Role-specific permissions, CSRF-protected forms, password hashing, and
  parameterized SQLite queries.
- Login preserves the email on credential errors, supports password visibility,
  and prevents duplicate form submissions.

## Easypaisa payments

Live payment processing is not enabled yet. Easypaisa merchant integration
requires merchant-specific API documentation and a publicly reachable HTTPS
callback URL; the local `127.0.0.1` development server cannot receive payment
callbacks. The ledger can record payments made through cash, Easypaisa, bank
transfer, or card manually; this is not provider verification or a live
checkout. Never add merchant secrets to source code. Configure them as server
environment variables only after the official merchant flow and callback
verification have been confirmed.

Existing appointments created before fee snapshots were introduced retain a
zero fee snapshot, shown as “Not recorded”; the app does not guess historical
prices or create backdated transactions.

## Tests

Run all unit tests, including website tests, with:

```text
python -m unittest -v
```

## Database tables

- `users`: doctors, patients, and receptionist accounts.
- `doctor_profiles` and `patient_profiles`: role-specific professional and contact details.
- `working_hours`: one regular schedule per doctor and weekday.
- `breaks`: recurring breaks per doctor and weekday.
- `days_off`: date-specific doctor unavailability.
- `appointments`: appointment time, duration, status, and booking source.
- `administrators`: privately bootstrapped administrator access linked to a user account.
- `clinical_records`: clinician-entered visit notes, prescriptions, lab orders, and follow-ups.
- `queue_entries`: daily check-in tokens and queue status for appointments.
- `financial_transactions`: the manual, append-only payment and expense ledger.
#   C l i n i c - p r o j e c t  
 #   C l i n i c - p r o j e c t  
 #   C l i n i c - p r o j e c t  
 #   C l i n i c - p r o j e c t  
 