import os
import tempfile
import unittest
from datetime import date, datetime, time, timedelta

from main import Clinic, ClinicError


class ClinicBookingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.clinic = Clinic(os.path.join(self.temp_dir.name, "test.db"))
        self.doctor_id = self.clinic.register(
            "doctor", "Dr Test", "doctor@example.com", "doctorpass123"
        )
        self.clinic.update_doctor_profile(
            self.doctor_id,
            "Family Medicine",
            "Sample profile for appointment tests.",
            1500,
            qualifications="MBBS, FCPS",
            years_experience=5,
            conditions_treated="High blood pressure, diabetes",
        )
        self.patient_id = self.clinic.register(
            "patient", "Patient One", "patient@example.com", "patientpass123"
        )
        self.other_patient_id = self.clinic.register(
            "patient", "Patient Two", "patient2@example.com", "patientpass123"
        )
        self.day = date.today() + timedelta(days=1)
        self.clinic.set_working_hours(
            self.doctor_id, self.day.weekday(), "09:00", "17:00"
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def book(self, start, duration=30, patient_id=None):
        return self.clinic.book(
            self.doctor_id,
            patient_id or self.patient_id,
            self.day.isoformat(),
            start,
            duration,
            "patient",
        )

    def test_partial_overlap_is_rejected_but_back_to_back_is_allowed(self):
        self.book("09:00", 30)
        with self.assertRaises(ClinicError):
            self.book("09:15", 30)
        self.assertIsInstance(self.book("09:30", 30), int)

    def test_break_and_schedule_boundaries_are_enforced(self):
        self.clinic.add_break(self.doctor_id, self.day.weekday(), "12:00", "13:00")
        with self.assertRaises(ClinicError):
            self.book("12:30", 30, self.other_patient_id)
        self.assertIsInstance(self.book("16:30", 30, self.other_patient_id), int)
        with self.assertRaises(ClinicError):
            self.book("16:45", 30, self.other_patient_id)

    def test_availability_hides_gaps_shorter_than_requested_duration(self):
        self.book("09:00", 30)
        self.clinic.add_break(self.doctor_id, self.day.weekday(), "11:00", "11:30")
        intervals = self.clinic.available_intervals(
            self.doctor_id, self.day.isoformat(), 91
        )
        self.assertEqual(intervals, [("11:30", "17:00")])

    def test_same_day_availability_does_not_show_past_start_times(self):
        today = date.today()
        self.clinic.set_working_hours(self.doctor_id, today.weekday(), "00:00", "23:59")
        now = datetime.now()
        cutoff = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
        intervals = self.clinic.available_intervals(
            self.doctor_id, today.isoformat(), 1
        )
        if cutoff.date() > today or cutoff.time() >= time(23, 59):
            self.assertEqual(intervals, [])
        else:
            self.assertTrue(intervals)
            self.assertGreaterEqual(intervals[0][0], cutoff.strftime("%H:%M"))

    def test_booking_and_reschedule_cannot_cross_midnight(self):
        with self.assertRaises(ClinicError):
            self.clinic.book(
                self.doctor_id,
                self.patient_id,
                self.day.isoformat(),
                "23:30",
                60,
                "patient",
            )

        appointment_id = self.book("09:00")
        actor = {"user_id": self.patient_id, "role": "patient"}
        with self.assertRaises(ClinicError):
            self.clinic.reschedule(
                appointment_id, actor, self.day.isoformat(), "23:30", 60
            )
        with self.clinic.connection() as connection:
            saved = connection.execute(
                "SELECT start_time FROM appointments WHERE appointment_id = ?",
                (appointment_id,),
            ).fetchone()
        self.assertEqual(saved["start_time"], "09:00")

    def test_directory_schedule_reports_breaks_days_off_and_blocked_doctors(self):
        availability = self.clinic.get_day_availability(
            self.doctor_id, self.day.isoformat(), 60
        )
        self.assertEqual(availability["working_hours"], ("09:00", "17:00"))
        self.assertEqual(
            availability["available"], [("09:00", "17:00")]
        )

        self.clinic.add_break(self.doctor_id, self.day.weekday(), "12:00", "13:00")
        availability = self.clinic.get_day_availability(
            self.doctor_id, self.day.isoformat(), 60
        )
        self.assertEqual(availability["breaks"], [("12:00", "13:00")])
        self.assertEqual(
            availability["available"],
            [("09:00", "12:00"), ("13:00", "17:00")],
        )

        unscheduled = self.clinic.register(
            "doctor", "Dr No Schedule", "noschedule@example.com", "doctorpass123"
        )
        self.clinic.update_doctor_profile(
            unscheduled,
            "Family Medicine",
            "Sample profile with no hours configured.",
            1400,
            qualifications="MBBS, MCPS",
            years_experience=4,
            conditions_treated="Seasonal infections",
        )
        availability = self.clinic.get_day_availability(
            unscheduled, self.day.isoformat(), 30
        )
        self.assertIn("No working hours", availability["reason"])

        self.clinic.set_doctor_blocked(self.doctor_id, True)
        availability = self.clinic.get_day_availability(
            self.doctor_id, self.day.isoformat(), 30
        )
        self.assertIn("not accepting", availability["reason"])
        self.clinic.set_doctor_blocked(self.doctor_id, False)

        self.clinic.mark_day_off(self.doctor_id, self.day.isoformat(), "Leave")
        availability = self.clinic.get_day_availability(
            self.doctor_id, self.day.isoformat(), 30
        )
        self.assertEqual(availability["reason"], "Leave")

    def test_patient_cannot_have_overlapping_appointments_with_two_doctors(self):
        second_doctor = self.clinic.register(
            "doctor", "Dr Two", "doctor2@example.com", "doctorpass123"
        )
        self.clinic.update_doctor_profile(
            second_doctor,
            "Cardiology",
            "Sample profile for a second doctor.",
            2200,
            qualifications="MBBS, FCPS",
            years_experience=8,
            conditions_treated="Heart health assessment",
        )
        self.clinic.set_working_hours(
            second_doctor, self.day.weekday(), "09:00", "17:00"
        )
        self.book("10:00", 45)
        with self.assertRaises(ClinicError):
            self.clinic.book(
                second_doctor,
                self.patient_id,
                self.day.isoformat(),
                "10:30",
                30,
                "patient",
            )

    def test_cancel_releases_slot_and_cannot_cancel_twice(self):
        appointment_id = self.book("09:00")
        actor = {"user_id": self.patient_id, "role": "patient"}
        self.clinic.cancel(appointment_id, actor)
        self.assertIsInstance(self.book("09:00"), int)
        with self.assertRaises(ClinicError):
            self.clinic.cancel(appointment_id, actor)

    def test_failed_reschedule_preserves_original_booking(self):
        first_id = self.book("09:00")
        self.book("10:00", 30, self.other_patient_id)
        actor = {"user_id": self.patient_id, "role": "patient"}
        with self.assertRaises(ClinicError):
            self.clinic.reschedule(first_id, actor, self.day.isoformat(), "10:15", 30)
        with self.clinic.connection() as connection:
            original = connection.execute(
                "SELECT start_time FROM appointments WHERE appointment_id = ?",
                (first_id,),
            ).fetchone()
        self.assertEqual(original["start_time"], "09:00")

    def test_booking_requires_schedule_and_blocked_doctor_cannot_book(self):
        unscheduled = self.clinic.register(
            "doctor", "Dr Unscheduled", "newdoctor@example.com", "doctorpass123"
        )
        self.clinic.update_doctor_profile(
            unscheduled,
            "Family Medicine",
            "Sample profile with no hours configured.",
            1400,
            qualifications="MBBS, MCPS",
            years_experience=4,
            conditions_treated="Seasonal infections",
        )
        with self.assertRaises(ClinicError):
            self.clinic.book(
                unscheduled, self.patient_id, self.day.isoformat(), "09:00", 30, "patient"
            )
        self.clinic.set_doctor_blocked(self.doctor_id, True)
        with self.assertRaises(ClinicError):
            self.book("09:00")

    def test_receptionist_signup_blocking_and_no_show_are_supported(self):
        receptionist_id = self.clinic.register(
            "receptionist",
            "Reception Test",
            "reception@example.com",
            "receptionpass123",
        )
        self.clinic.set_receptionist_blocked(receptionist_id, True)
        with self.assertRaises(ClinicError):
            self.clinic.login("reception@example.com", "receptionpass123")
        self.clinic.set_receptionist_blocked(receptionist_id, False)
        receptionist = self.clinic.login(
            "reception@example.com", "receptionpass123"
        )

        appointment_id = self.book("09:00")
        with self.clinic.connection() as connection:
            connection.execute(
                """
                UPDATE appointments
                SET appointment_date = ?, start_time = ?, end_time = ?
                WHERE appointment_id = ?
                """,
                (
                    (date.today() - timedelta(days=1)).isoformat(),
                    "09:00",
                    "09:30",
                    appointment_id,
                ),
            )
        self.clinic.mark_no_show(appointment_id, receptionist)
        with self.clinic.connection() as connection:
            record = connection.execute(
                "SELECT status FROM appointments WHERE appointment_id = ?",
                (appointment_id,),
            ).fetchone()
        self.assertEqual(record["status"], "no_show")

    def test_cancellation_requires_at_least_two_hours(self):
        near_day = date.today()
        near_hour = (datetime.now() + timedelta(hours=1)).replace(
            minute=0, second=0, microsecond=0
        )
        if near_hour.date() > near_day:
            near_day = near_hour.date()
        self.clinic.set_working_hours(
            self.doctor_id, near_day.weekday(), "00:00", "23:59"
        )
        near_time = near_hour.strftime("%H:%M")
        appointment_id = self.clinic.book(
            self.doctor_id,
            self.patient_id,
            near_day.isoformat(),
            near_time,
            30,
            "patient",
        )
        actor = {"user_id": self.patient_id, "role": "patient"}
        with self.assertRaises(ClinicError):
            self.clinic.cancel(appointment_id, actor)

    def test_patient_contact_records_validate_and_enforce_ownership(self):
        patient_id = self.clinic.register(
            "patient",
            "Contact Patient",
            "contact@example.com",
            "patientpass123",
            {
                "phone": "+92 300 1234567",
                "date_of_birth": "1990-04-12",
                "emergency_contact_name": "Family Contact",
                "emergency_contact_phone": "+92 301 7654321",
            },
        )
        patient_actor = {"user_id": patient_id, "role": "patient"}
        profile = self.clinic.get_patient_profile(patient_id)
        self.assertEqual(profile["phone"], "+92 300 1234567")
        self.assertEqual(profile["date_of_birth"], "1990-04-12")

        updated_details = {
            "phone": "+92 300 5551234",
            "date_of_birth": "1990-04-12",
            "emergency_contact_name": "",
            "emergency_contact_phone": "",
        }
        self.clinic.update_patient_profile(
            patient_id, updated_details, patient_actor
        )
        self.assertEqual(
            self.clinic.get_patient_profile(patient_id)["phone"],
            "+92 300 5551234",
        )

        with self.assertRaises(ClinicError):
            self.clinic.update_patient_profile(
                self.other_patient_id, updated_details, patient_actor
            )
        with self.assertRaises(ClinicError):
            self.clinic.update_patient_profile(
                patient_id,
                {**updated_details, "emergency_contact_name": "Name"},
                patient_actor,
            )
        with self.assertRaises(ClinicError):
            self.clinic.register(
                "patient",
                "Future Patient",
                "future@example.com",
                "patientpass123",
                {
                    "phone": "123456789",
                    "date_of_birth": (date.today() + timedelta(days=1)).isoformat(),
                },
            )

    def test_doctor_archive_hides_future_booking_but_preserves_history(self):
        self.clinic.update_doctor_profile(
            self.doctor_id,
            "Family Medicine",
            "Sample profile",
            1800,
            qualifications="MBBS, MCPS",
            years_experience=6,
            conditions_treated="High blood pressure, diabetes",
        )
        appointment_id = self.book("09:00")
        self.clinic.set_doctor_listed(self.doctor_id, False)

        self.assertNotIn(
            self.doctor_id,
            [doctor["user_id"] for doctor in self.clinic.list_doctors()],
        )
        self.assertIn(
            self.doctor_id,
            [
                doctor["user_id"]
                for doctor in self.clinic.list_doctors(include_unlisted=True)
            ],
        )
        self.assertEqual(
            self.clinic.appointments_for_patient(self.patient_id)[0]["appointment_id"],
            appointment_id,
        )
        with self.assertRaises(ClinicError):
            self.book("10:00")

    def test_financial_ledger_prevents_overpayment_and_duplicate_form_submission(self):
        self.clinic.update_doctor_profile(
            self.doctor_id,
            "Family Medicine",
            "Sample profile",
            1000,
            qualifications="MBBS, MCPS",
            years_experience=6,
            conditions_treated="High blood pressure",
        )
        appointment_id = self.book("09:00")
        receptionist_id = self.clinic.register(
            "receptionist",
            "Ledger Receptionist",
            "ledger@example.com",
            "receptionpass123",
        )
        receptionist = {
            "user_id": receptionist_id,
            "role": "receptionist",
        }
        payment_id = self.clinic.record_payment(
            appointment_id,
            400,
            "cash",
            "",
            "",
            receptionist,
            "payment-request-key-0001",
        )
        with self.assertRaises(ClinicError):
            self.clinic.record_payment(
                appointment_id,
                400,
                "cash",
                "",
                "",
                receptionist,
                "payment-request-key-0001",
            )
        self.clinic.record_payment(
            appointment_id,
            600,
            "easypaisa",
            "EP-123",
            "",
            receptionist,
            "payment-request-key-0002",
        )
        with self.assertRaises(ClinicError):
            self.clinic.record_payment(
                appointment_id,
                1,
                "cash",
                "",
                "",
                receptionist,
                "payment-request-key-0003",
            )

        self.clinic.cancel(
            appointment_id,
            {"user_id": self.patient_id, "role": "patient"},
        )
        refund_id = self.clinic.record_refund(
            appointment_id,
            250,
            "easypaisa",
            "REF-123",
            "Appointment cancelled",
            receptionist,
            "refund-request-key-0001",
        )
        with self.assertRaises(ClinicError):
            self.clinic.record_refund(
                appointment_id,
                751,
                "cash",
                "",
                "",
                receptionist,
                "refund-request-key-0002",
            )
        self.clinic.record_expense(
            150,
            "Clinic supplies",
            "cash",
            "Gloves and sanitizer",
            "",
            receptionist,
            "expense-request-key-0001",
        )
        summary = self.clinic.financial_summary(date.today().isoformat(), "day")
        self.assertEqual(summary["gross_payments_pkr"], 1000)
        self.assertEqual(summary["refunds_pkr"], 250)
        self.assertEqual(summary["expenses_pkr"], 150)
        self.assertEqual(summary["net_collections_pkr"], 750)
        self.assertEqual(summary["operating_balance_pkr"], 600)
        self.assertEqual(len(summary["transactions"]), 4)
        self.assertEqual(
            self.clinic.financial_transaction(refund_id)["transaction_type"],
            "refund",
        )
        with self.assertRaises(ClinicError):
            self.clinic.record_expense(
                100,
                "Unauthorized",
                "cash",
                "",
                "",
                {"user_id": self.patient_id, "role": "patient"},
            )

    def test_clinical_records_are_limited_to_the_patient_and_treating_doctor(self):
        appointment_id = self.book("09:00")
        with self.assertRaises(ClinicError):
            self.clinic.create_clinical_record(
                self.doctor_id,
                appointment_id,
                "prescription",
                "Visit prescription",
                "Clinician-entered directions",
            )

        with self.clinic.connection() as connection:
            connection.execute(
                """
                UPDATE appointments
                SET appointment_date = ?, start_time = '09:00', end_time = '09:30'
                WHERE appointment_id = ?
                """,
                ((date.today() - timedelta(days=1)).isoformat(), appointment_id),
            )

        record_id = self.clinic.create_clinical_record(
            self.doctor_id,
            appointment_id,
            "prescription",
            "Visit prescription",
            "Medicine and dose as directed by the treating clinician.",
        )
        patient_record = self.clinic.clinical_record(
            record_id, {"user_id": self.patient_id, "role": "patient"}
        )
        self.assertEqual(patient_record["record_type"], "prescription")
        self.assertEqual(patient_record["patient_name"], "Patient One")
        doctor_records = self.clinic.clinical_records_for_user(
            self.doctor_id, "doctor"
        )
        self.assertEqual([record["record_id"] for record in doctor_records], [record_id])
        with self.assertRaises(ClinicError):
            self.clinic.clinical_record(
                record_id, {"user_id": self.other_patient_id, "role": "patient"}
            )
        with self.assertRaises(ClinicError):
            self.clinic.create_clinical_record(
                self.doctor_id,
                appointment_id,
                "follow_up",
                "Follow-up",
                "Return to clinic.",
            )

    def test_queue_tokens_are_idempotent_and_status_changes_follow_transitions(self):
        receptionist_id = self.clinic.register(
            "receptionist",
            "Queue Reception",
            "queue-reception@example.com",
            "receptionpass123",
        )
        receptionist = {"user_id": receptionist_id, "role": "receptionist"}
        today = date.today().isoformat()
        appointment_ids = []
        with self.clinic.connection() as connection:
            for start_time in ("12:00", "13:00"):
                cursor = connection.execute(
                    """
                    INSERT INTO appointments (
                        doctor_id, patient_id, appointment_date, start_time,
                        end_time, duration_minutes, status, booked_by, created_at,
                        fee_pkr
                    ) VALUES (?, ?, ?, ?, ?, 30, 'active', 'receptionist', ?, 1500)
                    """,
                    (
                        self.doctor_id,
                        self.patient_id,
                        today,
                        start_time,
                        "12:30" if start_time == "12:00" else "13:30",
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )
                appointment_ids.append(cursor.lastrowid)

        first_token = self.clinic.check_in_appointment(appointment_ids[0], receptionist)
        self.assertEqual(first_token, 1)
        self.assertEqual(
            self.clinic.check_in_appointment(appointment_ids[0], receptionist), 1
        )
        self.assertEqual(
            self.clinic.check_in_appointment(appointment_ids[1], receptionist), 2
        )
        queue = self.clinic.queue_entries_for_date(today)
        self.assertEqual([row["token_number"] for row in queue], [1, 2])
        self.clinic.update_queue_status(queue[0]["entry_id"], "called", receptionist)
        with self.assertRaises(ClinicError):
            self.clinic.update_queue_status(queue[1]["entry_id"], "completed", receptionist)
        self.clinic.update_queue_status(queue[0]["entry_id"], "completed", receptionist)
        summary = self.clinic.operational_summary(today)
        self.assertEqual(summary["appointment_statuses"]["active"], 2)
        self.assertEqual(summary["queue_statuses"]["completed"], 1)

        invoice = self.clinic.appointment_invoice(
            appointment_ids[0], {"user_id": self.patient_id, "role": "patient"}
        )
        self.assertEqual(invoice["appointment"]["fee_pkr"], 1500)
        with self.assertRaises(ClinicError):
            self.clinic.appointment_invoice(
                appointment_ids[0],
                {"user_id": self.other_patient_id, "role": "patient"},
            )

    def test_admin_setup_token_is_one_time_and_admin_is_protected_from_blocking(self):
        setup_token = "test-only-private-admin-bootstrap-token-123456"
        with self.assertRaises(ClinicError):
            self.clinic.create_admin(
                "Clinic Admin",
                "admin@example.com",
                "a-very-long-admin-password",
                "wrong-token",
                setup_token,
            )
        admin_id = self.clinic.create_admin(
            "Clinic Admin",
            "admin@example.com",
            "a-very-long-admin-password",
            setup_token,
            setup_token,
        )
        self.assertTrue(self.clinic.admin_exists())
        self.assertTrue(self.clinic.is_admin(admin_id))
        with self.assertRaises(ClinicError):
            self.clinic.create_admin(
                "Second Admin",
                "admin2@example.com",
                "another-long-admin-password",
                setup_token,
                setup_token,
            )
        with self.assertRaises(ClinicError):
            self.clinic.set_receptionist_blocked(admin_id, True)


if __name__ == "__main__":
    unittest.main()
