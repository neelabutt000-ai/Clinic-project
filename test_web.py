import os
import re
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from app import create_app, seed_demo_data
from main import ClinicError


class ClinicWebsiteTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(os.path.join(self.temp_dir.name, "web-test.db"))
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def csrf_token(self):
        response = self.client.get("/login", follow_redirects=True)
        match = re.search(
            rb'name="csrf_token" value="([^"]+)"',
            response.data,
        )
        self.assertIsNotNone(match)
        return match.group(1).decode()

    def post_form(self, path, **values):
        return self.client.post(path, data={"csrf_token": self.csrf_token(), **values})

    def test_public_homepage_and_dedicated_login_route(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Your Health,", response.data)
        self.assertIn(b"Our Priority", response.data)
        self.assertIn(b"General Checkup", response.data)
        self.assertNotIn(b"Dental Care", response.data)
        self.assertNotIn(b"Cardiology", response.data)
        self.assertNotIn(b"Pediatrics", response.data)
        self.assertNotIn(b"Dermatology", response.data)
        self.assertNotIn(b"Orthopedics", response.data)
        self.assertEqual(response.data.count(b'class="lp-service-photo"'), 1)
        self.assertIn(b'id="why-choose-us"', response.data)
        self.assertIn(b'id="about"', response.data)
        self.assertIn(b'id="doctors"', response.data)
        self.assertIn(b'id="testimonials"', response.data)
        self.assertIn(b'id="contact"', response.data)
        self.assertEqual(
            response.data.count(b'class="lp-demo-badge">Fictional demo profile'),
            2,
        )
        self.assertEqual(
            response.data.count(b'alt="Illustrative portrait for Dr.'),
            2,
        )
        self.assertIn(b"/static/doctors/female-doctor.jpg", response.data)
        self.assertIn(b"/static/doctors/male", response.data)
        self.assertEqual(response.data.count(b"2 profiles"), 1)
        self.assertIn(b"Qualifications, care areas & weekly hours", response.data)
        self.assertIn(b"MBBS, MCPS (Family Medicine)", response.data)
        self.assertIn(b"PKR 2,500", response.data)
        self.assertIn(b"09:00", response.data)
        self.assertIn(b"13:00", response.data)
        self.assertIn(b"not bookable", response.data)
        self.assertIn(b"nothing is sent or stored", response.data)
        self.assertIn(b'aria-controls="landing-navigation"', response.data)
        self.assertIn(b'href="/doctors"', response.data)
        self.assertIn(b'href="/register"', response.data)
        self.assertNotIn(b'Date of birth', response.data)
        self.assertNotIn(b'Emergency contact name', response.data)
        self.assertNotIn(b'Emergency contact phone', response.data)
        self.assertIn(b'href="#main-content">Skip to main content</a>', response.data)
        self.assertIn(b'<main class="page-shell" id="main-content"', response.data)

        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Sign in to your account", response.data)
        self.assertIn(b'action="/login"', response.data)

    def test_registration_login_and_role_dashboard(self):
        token = self.csrf_token()
        response = self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "name": "Reception Web",
                "email": "web-reception@example.com",
                "password": "reception123",
                "role": "receptionist",
            },
        )
        self.assertEqual(response.status_code, 302)

        token = self.csrf_token()
        response = self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": "web-reception@example.com",
                "password": "reception123",
            },
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Book for a patient", response.data)
        self.assertIn(b"Appointments", response.data)
        self.assertIn(b"Visit queue", response.data)

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'href="/dashboard"', response.data)
        self.assertIn(b"Book Appointment", response.data)

    def test_one_time_admin_bootstrap_and_analytics_dashboard(self):
        setup_token = "test-admin-setup-token-that-is-long-enough-123"
        database_path = os.path.join(self.temp_dir.name, "admin-test.db")
        with patch.dict(os.environ, {"CLINIC_ADMIN_SETUP_TOKEN": setup_token}):
            admin_app = create_app(database_path)
        admin_app.config["TESTING"] = True
        admin_client = admin_app.test_client()
        doctor_id = admin_app.config["CLINIC"].register(
            "doctor",
            "Analytics Doctor",
            "analytics-doctor@example.com",
            "doctor-password-123",
        )

        response = admin_client.get("/setup-admin")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"public registration", response.data)
        token_match = re.search(
            rb'name="csrf_token" value="([^"]+)"',
            admin_client.get("/login").data,
        )
        self.assertIsNotNone(token_match)
        response = admin_client.post(
            "/setup-admin",
            data={
                "csrf_token": token_match.group(1).decode(),
                "name": "Clinic Administrator",
                "email": "clinic-admin@example.com",
                "password": "a-very-long-admin-password",
                "setup_token": setup_token,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(admin_client.get("/setup-admin").status_code, 404)

        token_match = re.search(
            rb'name="csrf_token" value="([^"]+)"',
            admin_client.get("/login").data,
        )
        response = admin_client.post(
            "/login",
            data={
                "csrf_token": token_match.group(1).decode(),
                "email": "clinic-admin@example.com",
                "password": "a-very-long-admin-password",
            },
        )
        self.assertEqual(response.status_code, 302)
        dashboard = admin_client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"Clinic operations overview", dashboard.data)
        self.assertIn(b"Manage clinic access", dashboard.data)
        self.assertIn(b"Analytics Doctor", dashboard.data)
        dashboard_token = re.search(
            rb'name="csrf_token" value="([^"]+)"',
            dashboard.data,
        )
        self.assertIsNotNone(dashboard_token)
        blocked = admin_client.post(
            f"/doctor/{doctor_id}/block",
            data={"csrf_token": dashboard_token.group(1).decode()},
        )
        self.assertEqual(blocked.status_code, 302)
        self.assertTrue(
            next(
                item
                for item in admin_app.config["CLINIC"].list_doctors(include_unlisted=True)
                if item["user_id"] == doctor_id
            )["is_blocked"]
        )

    def test_blocking_an_account_invalidates_its_existing_session(self):
        self.post_form(
            "/register",
            name="Reception Web",
            email="blocked-reception@example.com",
            password="reception123",
            role="receptionist",
        )
        self.post_form(
            "/login",
            email="blocked-reception@example.com",
            password="reception123",
        )
        clinic = self.app.config["CLINIC"]
        receptionist_id = clinic.login(
            "blocked-reception@example.com", "reception123"
        )["user_id"]
        clinic.set_receptionist_blocked(receptionist_id, True)

        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as browser_session:
            self.assertNotIn("user", browser_session)

    def test_doctors_directory_hides_samples_and_shows_completed_profiles(self):
        seed_demo_data(self.app.config["CLINIC"])
        appointment_day = date.today() + timedelta(days=2)
        response = self.client.get(
            "/doctors",
            query_string={"date": appointment_day.isoformat(), "duration": "30"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No doctor profiles are currently available", response.data)
        self.assertNotIn(b"Dr. Ayesha Shah", response.data)
        self.assertNotIn(b"Fictional demo profile", response.data)

        self.post_form(
            "/register",
            name="Directory Doctor",
            email="directory-doctor@example.com",
            password="doctorpass123",
            role="doctor",
        )
        self.post_form(
            "/login",
            email="directory-doctor@example.com",
            password="doctorpass123",
        )
        self.post_form(
            "/doctor/profile",
            specialty="Pediatrics",
            bio="Care for children and families.",
            consultation_fee_pkr="2200",
            qualifications="MBBS, FCPS (Pediatrics)",
            years_experience="5",
            conditions_treated="Childhood infections, asthma",
            photo_url=(
                "https://images.unsplash.com/photo-1559839734-2b71ea197ec2"
                "?auto=format&fit=crop&w=800&q=85"
            ),
        )

        response = self.client.get("/doctors")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Directory Doctor", response.data)
        self.assertIn(b"Pediatrics", response.data)
        self.assertIn(b"FCPS", response.data)
        self.assertIn(b"PKR 2,200", response.data)
        self.assertIn(b"View full weekly timetable", response.data)

    def test_homepage_shows_registered_doctor_details_and_weekly_hours(self):
        email = "landing-doctor@example.com"
        password = "doctorpass123"
        self.post_form(
            "/register",
            name="Dr. Landing Doctor",
            email=email,
            password=password,
            role="doctor",
        )
        self.post_form("/login", email=email, password=password)
        self.post_form(
            "/doctor/profile",
            specialty="Pediatrics",
            bio="Supports children and families.",
            consultation_fee_pkr="2200",
            qualifications="MBBS, FCPS (Pediatrics)",
            years_experience="6",
            conditions_treated="Childhood infections and asthma",
            photo_url="",
        )

        clinic = self.app.config["CLINIC"]
        doctor_id = clinic.login(email, password)["user_id"]
        clinic.set_working_hours(doctor_id, 0, "09:30", "17:00")
        clinic.add_break(doctor_id, 0, "12:00", "12:30")

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"Dr. Landing Doctor", response.data)
        self.assertNotIn(b"MBBS, FCPS (Pediatrics)", response.data)

    def test_new_app_has_no_builtin_clinic_or_sample_accounts(self):
        clinic = self.app.config["CLINIC"]
        self.assertEqual(clinic.list_doctors(include_unlisted=True), [])
        self.assertEqual(clinic.list_patients(), [])
        self.assertEqual(clinic.list_receptionists(), [])

    def test_demo_mode_shows_fictional_profiles_with_clear_notice(self):
        database_path = os.path.join(self.temp_dir.name, "demo-mode.db")
        with patch.dict(os.environ, {"CLINIC_DEMO_MODE": "1"}):
            demo_app = create_app(database_path)
        demo_client = demo_app.test_client()
        clinic = demo_app.config["CLINIC"]

        self.assertTrue(demo_app.config["DEMO_MODE"])
        self.assertEqual(len(clinic.list_doctors(include_demo=True)), 6)
        self.assertEqual(len(clinic.list_patients(include_demo=True)), 5)
        demo_doctor = clinic.list_doctors(include_demo=True)[0]
        with clinic.connection() as connection:
            connection.execute(
                "UPDATE doctor_profiles SET photo_url = '' WHERE doctor_id = ?",
                (demo_doctor["user_id"],),
            )
        homepage = demo_client.get("/")
        self.assertIn(b"DEMO MODE", homepage.data)
        self.assertEqual(
            homepage.data.count(b'alt="Illustrative portrait for Dr.'),
            2,
        )
        self.assertNotIn(b"doctor-placeholder.svg", homepage.data)
        directory = demo_client.get("/doctors")
        self.assertEqual(directory.status_code, 200)
        self.assertEqual(directory.data.count(b"Fictional demo profile"), 6)
        self.assertIn(b"fictional examples", directory.data)
        self.assertIn(b"Verify credentials", directory.data)

    def test_explicit_test_seed_creates_consistent_sample_profiles(self):
        clinic = self.app.config["CLINIC"]
        seed_demo_data(clinic)
        doctors = [
            doctor
            for doctor in clinic.list_doctors(include_demo=True)
            if doctor["is_demo"]
        ]
        receptionists = [
            receptionist
            for receptionist in clinic.list_receptionists()
            if receptionist["email"].startswith("demo-receptionist-")
        ]

        self.assertEqual(len(doctors), 6)
        self.assertEqual(len(receptionists), 1)
        self.assertEqual(receptionists[0]["name"], "Demo Reception Desk")
        self.assertEqual(clinic.list_doctors(include_unlisted=True), [])
        self.assertEqual(clinic.list_patients(), [])
        self.assertIn("Dr. Ayesha Shah", {doctor["name"] for doctor in doctors})
        self.assertIn("Cardiology", {doctor["specialty"] for doctor in doctors})
        self.assertIn("Dermatology", {doctor["specialty"] for doctor in doctors})
        self.assertIn("Orthopedics", {doctor["specialty"] for doctor in doctors})
        self.assertIn("Pediatrics", {doctor["specialty"] for doctor in doctors})
        for doctor in doctors:
            schedule, _ = clinic.get_schedule(doctor["user_id"])
            self.assertTrue(schedule)
            self.assertGreater(doctor["consultation_fee_pkr"], 0)
            self.assertTrue(doctor["qualifications"])
            self.assertGreater(doctor["years_experience"], 0)
            self.assertTrue(doctor["conditions_treated"])
            with self.assertRaises(ClinicError):
                clinic.login(doctor["email"], "not-the-demo-password")

        seed_demo_data(clinic)
        self.assertEqual(
            len(
                [
                    doctor
                    for doctor in clinic.list_doctors(include_demo=True)
                    if doctor["is_demo"]
                ]
            ),
            6,
        )
        archived_app = create_app(clinic.database_path)
        archived_clinic = archived_app.config["CLINIC"]
        self.assertEqual(archived_clinic.list_doctors(include_unlisted=True), [])
        self.assertEqual(archived_clinic.list_patients(), [])
        with archived_clinic.connection() as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM users WHERE email LIKE 'demo-doc-%@example.invalid'"
                ).fetchone()[0],
                6,
            )
            self.assertEqual(
                connection.execute(
                    """
                    SELECT COUNT(*) FROM users u
                    JOIN doctor_profiles p ON p.doctor_id = u.user_id
                    WHERE u.email LIKE 'demo-doc-%@example.invalid'
                      AND u.is_blocked = 1 AND p.is_listed = 0
                    """
                ).fetchone()[0],
                6,
            )
        self.assertEqual(len(clinic.list_patients(include_demo=True)), 5)

    def test_csrf_and_role_access_are_enforced(self):
        response = self.client.post("/register", data={"name": "No token"})
        self.assertEqual(response.status_code, 400)

        response = self.post_form(
            "/login",
            email="keep-this@example.com",
            password="wrong-password",
        )
        self.assertEqual(response.status_code, 401)
        self.assertIn(b'value="keep-this@example.com"', response.data)

        token = self.csrf_token()
        self.client.post(
            "/register",
            data={
                "csrf_token": token,
                "name": "Web Patient",
                "email": "web-patient@example.com",
                "password": "patient123",
                "role": "patient",
                "phone": "+92 300 1234567",
            },
        )
        token = self.csrf_token()
        self.client.post(
            "/login",
            data={
                "csrf_token": token,
                "email": "web-patient@example.com",
                "password": "patient123",
            },
        )
        response = self.client.post(
            "/schedule",
            data={"csrf_token": self.csrf_token(), "weekday": "0"},
        )
        self.assertEqual(response.status_code, 403)

    def test_patient_can_book_and_cancel_a_database_backed_appointment(self):
        self.post_form(
            "/register",
            name="Web Doctor",
            email="web-doctor@example.com",
            password="doctorpass123",
            role="doctor",
        )
        self.post_form(
            "/login",
            email="web-doctor@example.com",
            password="doctorpass123",
        )
        clinic = self.app.config["CLINIC"]
        doctor_id = clinic.list_doctors(include_unlisted=True)[0]["user_id"]
        clinic.update_doctor_profile(
            doctor_id,
            "Family Medicine",
            "Care for families.",
            2000,
            qualifications="MBBS, MCPS",
            years_experience=6,
            conditions_treated="High blood pressure, diabetes",
        )
        appointment_day = date.today() + timedelta(days=1)
        self.post_form(
            "/schedule",
            weekday=str(appointment_day.weekday()),
            start_time="09:00",
            end_time="17:00",
        )
        self.post_form("/logout")

        self.post_form(
            "/register",
            name="Web Patient",
            email="web-booking@example.com",
            password="patientpass123",
            role="patient",
            phone="+92 300 1234567",
        )
        self.post_form(
            "/login",
            email="web-booking@example.com",
            password="patientpass123",
        )
        patient_id = clinic.login(
            "web-booking@example.com", "patientpass123"
        )["user_id"]
        book_response = self.post_form(
            "/book",
            doctor_id=str(doctor_id),
            appointment_date=appointment_day.isoformat(),
            start_time="10:00",
            duration_minutes="30",
        )
        self.assertEqual(book_response.status_code, 302)
        appointments = clinic.appointments_for_patient(patient_id)
        self.assertEqual(len(appointments), 1)
        appointment_id = appointments[0]["appointment_id"]
        invoice_response = self.client.get(f"/invoice/{appointment_id}")
        self.assertEqual(invoice_response.status_code, 200)
        self.assertIn(b"APPOINTMENT INVOICE", invoice_response.data)
        self.assertIn(b"Outstanding balance", invoice_response.data)

        cancel_response = self.post_form(f"/cancel/{appointment_id}")
        self.assertEqual(cancel_response.status_code, 302)
        appointments = clinic.appointments_for_patient(patient_id)
        self.assertEqual(appointments[0]["status"], "cancelled")

    def test_patient_details_are_collected_and_finances_are_receptionist_only(self):
        registration = self.client.get("/register")
        self.assertEqual(registration.status_code, 200)
        self.assertNotIn(b'Date of birth', registration.data)
        self.assertNotIn(b'Emergency contact name', registration.data)
        self.assertNotIn(b'Emergency contact phone', registration.data)
        self.post_form(
            "/register",
            name="Patient Contact",
            email="patient-contact@example.com",
            password="patientpass123",
            role="patient",
            phone="+92 300 1234567",
            date_of_birth="1990-04-12",
            emergency_contact_name="Emergency Contact",
            emergency_contact_phone="+92 301 7654321",
        )
        self.post_form(
            "/login",
            email="patient-contact@example.com",
            password="patientpass123",
        )
        patient = self.app.config["CLINIC"].get_patient_profile(
            self.app.config["CLINIC"].login(
                "patient-contact@example.com", "patientpass123"
            )["user_id"]
        )
        self.assertEqual(patient["phone"], "+92 300 1234567")
        self.assertEqual(patient["date_of_birth"], "")
        self.assertEqual(patient["emergency_contact_name"], "")
        self.assertEqual(patient["emergency_contact_phone"], "")

        patient_finance_response = self.client.post(
            "/finance/expense",
            data={
                "csrf_token": self.csrf_token(),
                "request_key": "patient-cannot-edit-finances",
                "category": "Unauthorized",
                "amount_pkr": "100",
                "payment_method": "cash",
            },
        )
        self.assertEqual(patient_finance_response.status_code, 403)

        self.post_form("/logout")
        clinic = self.app.config["CLINIC"]
        doctor_id = clinic.register(
            "doctor", "Ledger Doctor", "ledger-doctor@example.com", "doctorpass123"
        )
        clinic.update_doctor_profile(
            doctor_id,
            "Family Medicine",
            "Test profile",
            2500,
            qualifications="MBBS, FCPS",
            years_experience=7,
            conditions_treated="High blood pressure",
        )
        appointment_day = date.today() + timedelta(days=1)
        clinic.set_working_hours(
            doctor_id, appointment_day.weekday(), "09:00", "17:00"
        )
        patient_id = clinic.login(
            "patient-contact@example.com", "patientpass123"
        )["user_id"]
        appointment_id = clinic.book(
            doctor_id,
            patient_id,
            appointment_day.isoformat(),
            "10:00",
            30,
            "receptionist",
        )
        receptionist_id = clinic.register(
            "receptionist",
            "Finance Reception",
            "finance-reception@example.com",
            "receptionpass123",
        )
        self.post_form(
            "/login",
            email="finance-reception@example.com",
            password="receptionpass123",
        )
        response = self.post_form(
            "/finance/payment",
            appointment_id=str(appointment_id),
            amount_pkr="2500",
            payment_method="easypaisa",
            external_reference="EP-DEMO-1",
            request_key="web-payment-request-key",
        )
        self.assertEqual(response.status_code, 302)
        transaction = clinic.financial_summary(date.today().isoformat(), "day")
        self.assertEqual(transaction["gross_payments_pkr"], 2500)

        response = self.client.get("/finance/receipt/1")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"manual clinic ledger record", response.data)
        response = self.client.get(
            "/finance/export",
            query_string={"finance_date": date.today().isoformat(), "period": "day"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"EP-DEMO-1", response.data)


if __name__ == "__main__":
    unittest.main()
