import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from urllib.parse import urlparse


DATABASE_PATH = os.path.join(os.path.dirname(__file__), "clinic.db")
WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


class ClinicError(Exception):
    """An expected validation or clinic operation error."""


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 200_000
    )
    return salt.hex() + ":" + password_hash.hex()


def verify_password(password, stored_hash):
    try:
        salt_hex, expected_hash = stored_hash.split(":", 1)
        actual_hash = hash_password(password, bytes.fromhex(salt_hex)).split(":", 1)[1]
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual_hash, expected_hash)


def parse_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ClinicError("Invalid date format. Use YYYY-MM-DD.")


def parse_time(value):
    try:
        parsed = time.fromisoformat(value)
        if parsed.second or parsed.microsecond:
            raise ValueError
        return parsed
    except (TypeError, ValueError):
        raise ClinicError("Invalid time format. Use HH:MM (24-hour).")


class Clinic:
    def __init__(self, database_path=DATABASE_PATH):
        self.database_path = database_path
        self.initialize_database()

    def connect(self):
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def connection(self):
        connection = self.connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize_database(self):
        with self.connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('doctor', 'patient', 'receptionist')),
                    is_blocked INTEGER NOT NULL DEFAULT 0 CHECK (is_blocked IN (0, 1))
                );

                CREATE TABLE IF NOT EXISTS doctor_profiles (
                    doctor_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                    specialty TEXT NOT NULL DEFAULT 'General Practitioner',
                    bio TEXT NOT NULL DEFAULT '',
                    consultation_fee_pkr INTEGER NOT NULL DEFAULT 0
                        CHECK (consultation_fee_pkr >= 0),
                    photo_url TEXT NOT NULL DEFAULT '',
                    qualifications TEXT NOT NULL DEFAULT '',
                    years_experience INTEGER NOT NULL DEFAULT 0
                        CHECK (years_experience BETWEEN 0 AND 80),
                    conditions_treated TEXT NOT NULL DEFAULT '',
                    is_listed INTEGER NOT NULL DEFAULT 1 CHECK (is_listed IN (0, 1))
                );

                INSERT OR IGNORE INTO doctor_profiles (doctor_id)
                SELECT user_id FROM users WHERE role = 'doctor';

                CREATE TABLE IF NOT EXISTS working_hours (
                    doctor_id INTEGER NOT NULL REFERENCES users(user_id),
                    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    PRIMARY KEY (doctor_id, weekday),
                    CHECK (start_time < end_time)
                );

                CREATE TABLE IF NOT EXISTS breaks (
                    break_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doctor_id INTEGER NOT NULL REFERENCES users(user_id),
                    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    CHECK (start_time < end_time)
                );

                CREATE TABLE IF NOT EXISTS days_off (
                    doctor_id INTEGER NOT NULL REFERENCES users(user_id),
                    off_date TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (doctor_id, off_date)
                );

                CREATE TABLE IF NOT EXISTS appointments (
                    appointment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doctor_id INTEGER NOT NULL REFERENCES users(user_id),
                    patient_id INTEGER NOT NULL REFERENCES users(user_id),
                    appointment_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
                    status TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'cancelled', 'no_show')),
                    booked_by TEXT NOT NULL CHECK (booked_by IN ('patient', 'receptionist')),
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS patient_profiles (
                    patient_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                    phone TEXT NOT NULL DEFAULT '',
                    date_of_birth TEXT NOT NULL DEFAULT '',
                    emergency_contact_name TEXT NOT NULL DEFAULT '',
                    emergency_contact_phone TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_appointments_doctor_date
                    ON appointments(doctor_id, appointment_date, status);
                CREATE INDEX IF NOT EXISTS idx_appointments_patient_date
                    ON appointments(patient_id, appointment_date, status);
                """
            )
            appointments_schema = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'appointments'"
            ).fetchone()
            if appointments_schema and "no_show" not in (appointments_schema["sql"] or "").lower():
                connection.execute("DROP INDEX IF EXISTS idx_appointments_doctor_date")
                connection.execute("DROP INDEX IF EXISTS idx_appointments_patient_date")
                connection.execute("ALTER TABLE appointments RENAME TO appointments_legacy")
                connection.executescript(
                    """
                    CREATE TABLE appointments (
                        appointment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        doctor_id INTEGER NOT NULL REFERENCES users(user_id),
                        patient_id INTEGER NOT NULL REFERENCES users(user_id),
                        appointment_date TEXT NOT NULL,
                        start_time TEXT NOT NULL,
                        end_time TEXT NOT NULL,
                        duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
                        status TEXT NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'cancelled', 'no_show')),
                        booked_by TEXT NOT NULL CHECK (booked_by IN ('patient', 'receptionist')),
                        created_at TEXT NOT NULL
                    );
                    INSERT INTO appointments (
                        appointment_id, doctor_id, patient_id, appointment_date,
                        start_time, end_time, duration_minutes, status, booked_by, created_at
                    )
                    SELECT
                        appointment_id, doctor_id, patient_id, appointment_date,
                        start_time, end_time, duration_minutes, status, booked_by, created_at
                    FROM appointments_legacy;
                    DROP TABLE appointments_legacy;
                    CREATE INDEX IF NOT EXISTS idx_appointments_doctor_date
                        ON appointments(doctor_id, appointment_date, status);
                    CREATE INDEX IF NOT EXISTS idx_appointments_patient_date
                        ON appointments(patient_id, appointment_date, status);
                    """
                )
            doctor_profile_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(doctor_profiles)")
            }
            doctor_profile_migrations = (
                (
                    "qualifications",
                    "ALTER TABLE doctor_profiles ADD COLUMN qualifications TEXT NOT NULL DEFAULT ''",
                ),
                (
                    "years_experience",
                    "ALTER TABLE doctor_profiles ADD COLUMN years_experience INTEGER NOT NULL DEFAULT 0 CHECK (years_experience BETWEEN 0 AND 80)",
                ),
                (
                    "conditions_treated",
                    "ALTER TABLE doctor_profiles ADD COLUMN conditions_treated TEXT NOT NULL DEFAULT ''",
                ),
                (
                    "is_listed",
                    "ALTER TABLE doctor_profiles ADD COLUMN is_listed INTEGER NOT NULL DEFAULT 1 CHECK (is_listed IN (0, 1))",
                ),
            )
            for column, migration in doctor_profile_migrations:
                if column not in doctor_profile_columns:
                    connection.execute(migration)
            connection.execute(
                """
                UPDATE doctor_profiles
                SET is_listed = 0
                WHERE qualifications = '' OR conditions_treated = ''
                   OR consultation_fee_pkr <= 0
                """
            )

            appointment_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(appointments)")
            }
            if "fee_pkr" not in appointment_columns:
                connection.execute(
                    """
                    ALTER TABLE appointments ADD COLUMN fee_pkr INTEGER NOT NULL
                    DEFAULT 0 CHECK (fee_pkr >= 0)
                    """
                )
            connection.execute(
                """
                INSERT OR IGNORE INTO patient_profiles (patient_id)
                SELECT user_id FROM users WHERE role = 'patient'
                """
            )
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS contact_messages (
                    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    service TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS financial_transactions (
                    transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    transaction_type TEXT NOT NULL
                        CHECK (transaction_type IN ('payment', 'refund', 'expense')),
                    appointment_id INTEGER REFERENCES appointments(appointment_id),
                    amount_pkr INTEGER NOT NULL CHECK (amount_pkr > 0),
                    payment_method TEXT NOT NULL
                        CHECK (payment_method IN ('cash', 'easypaisa', 'bank_transfer', 'card', 'other')),
                    category TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    external_reference TEXT NOT NULL DEFAULT '',
                    recorded_by INTEGER NOT NULL REFERENCES users(user_id),
                    created_at TEXT NOT NULL,
                    request_key TEXT NOT NULL UNIQUE
                );
                CREATE INDEX IF NOT EXISTS idx_financial_transactions_date
                    ON financial_transactions(created_at);
                CREATE INDEX IF NOT EXISTS idx_financial_transactions_appointment
                    ON financial_transactions(appointment_id, transaction_type);
                CREATE TABLE IF NOT EXISTS administrators (
                    user_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS clinical_records (
                    record_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    appointment_id INTEGER NOT NULL REFERENCES appointments(appointment_id),
                    doctor_id INTEGER NOT NULL REFERENCES users(user_id),
                    patient_id INTEGER NOT NULL REFERENCES users(user_id),
                    record_type TEXT NOT NULL
                        CHECK (record_type IN ('visit_note', 'prescription', 'lab_order', 'follow_up')),
                    title TEXT NOT NULL,
                    details TEXT NOT NULL,
                    follow_up_date TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_clinical_records_patient
                    ON clinical_records(patient_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_clinical_records_doctor
                    ON clinical_records(doctor_id, created_at);
                CREATE TABLE IF NOT EXISTS queue_entries (
                    entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    appointment_id INTEGER NOT NULL
                        REFERENCES appointments(appointment_id),
                    queue_date TEXT NOT NULL,
                    token_number INTEGER NOT NULL CHECK (token_number > 0),
                    status TEXT NOT NULL DEFAULT 'waiting'
                        CHECK (status IN ('waiting', 'called', 'completed', 'skipped')),
                    checked_in_at TEXT NOT NULL,
                    UNIQUE(queue_date, token_number),
                    UNIQUE(appointment_id, queue_date)
                );
                CREATE INDEX IF NOT EXISTS idx_queue_entries_date_status
                    ON queue_entries(queue_date, status, token_number);
                """
            )
            connection.execute(
                """
                UPDATE users SET is_blocked = 1
                WHERE email = 'receptionist@clinic.local' AND role = 'receptionist'
                """
            )

    def register(self, role, name, email, password, patient_details=None):
        if role not in ("doctor", "patient", "receptionist"):
            raise ClinicError("Invalid registration role.")
        name, email = name.strip(), email.strip().lower()
        if not name or not email or "@" not in email:
            raise ClinicError("Enter a valid name and email.")
        if len(password) < 8:
            raise ClinicError("Password must be at least 8 characters.")
        if role == "patient":
            patient_details = self._validate_patient_details(patient_details or {})
        try:
            with self.connection() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO users (name, email, password_hash, role)
                    VALUES (?, ?, ?, ?)
                    """,
                    (name, email, hash_password(password), role),
                )
                if role == "doctor":
                    connection.execute(
                        """
                        INSERT INTO doctor_profiles (doctor_id, specialty, is_listed)
                        VALUES (?, '', 0)
                        """,
                        (cursor.lastrowid,),
                    )
                elif role == "patient":
                    connection.execute(
                        """
                        INSERT INTO patient_profiles (
                            patient_id, phone, date_of_birth,
                            emergency_contact_name, emergency_contact_phone
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            cursor.lastrowid,
                            patient_details["phone"],
                            patient_details["date_of_birth"],
                            patient_details["emergency_contact_name"],
                            patient_details["emergency_contact_phone"],
                        ),
                    )
                return cursor.lastrowid
        except sqlite3.IntegrityError as error:
            if "users.email" in str(error):
                raise ClinicError("This email is already registered.")
            raise

    def create_admin(self, name, email, password, setup_token, expected_token):
        if (
            not isinstance(expected_token, str)
            or len(expected_token) < 32
            or not isinstance(setup_token, str)
            or not hmac.compare_digest(setup_token, expected_token)
        ):
            raise ClinicError("Administrator setup is unavailable or the setup token is invalid.")
        if not isinstance(name, str) or not isinstance(email, str):
            raise ClinicError("Enter a valid name and email.")
        if not isinstance(password, str) or len(password) < 12:
            raise ClinicError("Administrator passwords must be at least 12 characters.")
        name, email = name.strip(), email.strip().lower()
        if not name or len(name) > 120 or not email or "@" not in email:
            raise ClinicError("Enter a valid name and email.")

        try:
            with self.connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                if connection.execute(
                    "SELECT 1 FROM administrators LIMIT 1"
                ).fetchone():
                    raise ClinicError("Administrator setup has already been completed.")
                cursor = connection.execute(
                    """
                    INSERT INTO users (name, email, password_hash, role)
                    VALUES (?, ?, ?, 'receptionist')
                    """,
                    (name, email, hash_password(password)),
                )
                user_id = cursor.lastrowid
                connection.execute(
                    "INSERT INTO administrators (user_id, created_at) VALUES (?, ?)",
                    (user_id, datetime.now().isoformat(timespec="seconds")),
                )
                return user_id
        except sqlite3.IntegrityError as error:
            if "users.email" in str(error):
                raise ClinicError("This email is already registered.")
            raise

    def admin_exists(self):
        with self.connection() as connection:
            return connection.execute(
                "SELECT 1 FROM administrators LIMIT 1"
            ).fetchone() is not None

    def is_admin(self, user_id):
        with self.connection() as connection:
            return connection.execute(
                "SELECT 1 FROM administrators WHERE user_id = ?",
                (user_id,),
            ).fetchone() is not None

    def login(self, email, password):
        normalized_email = email.strip().lower()
        if normalized_email.startswith(
            ("demo-doc-", "demo-patient-", "demo-receptionist-")
        ) and normalized_email.endswith("@example.invalid"):
            raise ClinicError("Demo accounts cannot sign in.")
        with self.connection() as connection:
            user = connection.execute(
                "SELECT * FROM users WHERE email = ?", (normalized_email,)
            ).fetchone()
        if user is None or not verify_password(password, user["password_hash"]):
            raise ClinicError("Incorrect email or password.")
        if user["role"] in ("doctor", "receptionist") and user["is_blocked"]:
            raise ClinicError("Your account has been blocked.")
        return dict(user)

    def get_session_user(self, user_id):
        with self.connection() as connection:
            user = connection.execute(
                """
                SELECT user_id, name, role, is_blocked
                FROM users WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
        if user is None or (
            user["role"] in ("doctor", "receptionist") and user["is_blocked"]
        ):
            raise ClinicError("Your account has been blocked or no longer exists.")
        return dict(user)

    def list_doctors(self, include_unlisted=False, include_demo=False):
        with self.connection() as connection:
            return connection.execute(
                """
                SELECT u.user_id, u.name, u.email, u.is_blocked,
                       p.specialty, p.bio, p.consultation_fee_pkr, p.photo_url,
                       p.qualifications, p.years_experience, p.conditions_treated,
                       p.is_listed,
                       CASE WHEN u.email LIKE 'demo-doc-%@example.invalid'
                            THEN 1 ELSE 0 END AS is_demo
                FROM users u
                LEFT JOIN doctor_profiles p ON p.doctor_id = u.user_id
                WHERE u.role = 'doctor'
                  AND (? OR p.is_listed = 1)
                  AND (? OR u.email NOT LIKE 'demo-doc-%@example.invalid')
                ORDER BY u.name
                """,
                (int(include_unlisted), int(include_demo)),
            ).fetchall()

    def update_doctor_profile(
        self,
        doctor_id,
        specialty,
        bio,
        consultation_fee_pkr,
        photo_url="",
        qualifications="",
        years_experience=0,
        conditions_treated="",
    ):
        specialty = specialty.strip()
        bio = bio.strip()
        photo_url = photo_url.strip()
        qualifications = qualifications.strip()
        conditions_treated = conditions_treated.strip()
        if not specialty or len(specialty) > 80:
            raise ClinicError("Specialty must be between 1 and 80 characters.")
        if len(bio) > 800:
            raise ClinicError("The profile description cannot exceed 800 characters.")
        if not qualifications or len(qualifications) > 200:
            raise ClinicError("Enter qualifications (up to 200 characters).")
        if len(conditions_treated) > 1200:
            raise ClinicError("Conditions treated cannot exceed 1,200 characters.")
        if not conditions_treated:
            raise ClinicError("List the conditions and concerns you treat.")
        if (
            isinstance(consultation_fee_pkr, bool)
            or not isinstance(consultation_fee_pkr, int)
            or consultation_fee_pkr <= 0
        ):
            raise ClinicError("Consultation fee must be a positive whole number.")
        if (
            isinstance(years_experience, bool)
            or not isinstance(years_experience, int)
            or not 0 <= years_experience <= 80
        ):
            raise ClinicError("Experience must be a whole number between 0 and 80 years.")
        if photo_url:
            parsed_url = urlparse(photo_url)
            if not photo_url.startswith("/static/doctors/") and (
                parsed_url.scheme != "https"
                or parsed_url.hostname != "images.unsplash.com"
                or parsed_url.username
                or parsed_url.password
            ):
                raise ClinicError("Profile photos must use an HTTPS Unsplash image URL.")
        with self.connection() as connection:
            self._require_role(connection, doctor_id, "doctor")
            connection.execute(
                """
                INSERT INTO doctor_profiles
                    (doctor_id, specialty, bio, consultation_fee_pkr, photo_url,
                     qualifications, years_experience, conditions_treated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(doctor_id) DO UPDATE SET
                    specialty = excluded.specialty,
                    bio = excluded.bio,
                    consultation_fee_pkr = excluded.consultation_fee_pkr,
                    photo_url = excluded.photo_url,
                    qualifications = excluded.qualifications,
                    years_experience = excluded.years_experience,
                    conditions_treated = excluded.conditions_treated,
                    is_listed = 1
                """,
                (
                    doctor_id,
                    specialty,
                    bio,
                    consultation_fee_pkr,
                    photo_url,
                    qualifications,
                    years_experience,
                    conditions_treated,
                ),
            )

    def set_doctor_listed(self, doctor_id, listed):
        with self.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE doctor_profiles SET is_listed = ?
                WHERE doctor_id = ? AND EXISTS (
                    SELECT 1 FROM users WHERE user_id = ? AND role = 'doctor'
                )
                """,
                (int(bool(listed)), doctor_id, doctor_id),
            )
            if cursor.rowcount == 0:
                raise ClinicError("Doctor ID not found.")

    def set_doctor_blocked(self, doctor_id, blocked):
        with self.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE users SET is_blocked = ?
                WHERE user_id = ? AND role = 'doctor'
                """,
                (int(blocked), doctor_id),
            )
            if cursor.rowcount == 0:
                raise ClinicError("Doctor ID not found.")

    def set_receptionist_blocked(self, receptionist_id, blocked):
        with self.connection() as connection:
            cursor = connection.execute(
                """
                UPDATE users SET is_blocked = ?
                WHERE user_id = ? AND role = 'receptionist'
                  AND NOT EXISTS (
                      SELECT 1 FROM administrators WHERE user_id = users.user_id
                  )
                """,
                (int(blocked), receptionist_id),
            )
            if cursor.rowcount == 0:
                raise ClinicError("Receptionist ID not found or is a protected administrator.")

    def list_receptionists(self):
        with self.connection() as connection:
            return connection.execute(
                """
                SELECT user_id, name, email, is_blocked
                FROM users
                WHERE role = 'receptionist'
                  AND email <> 'receptionist@clinic.local'
                  AND user_id NOT IN (SELECT user_id FROM administrators)
                ORDER BY name
                """
            ).fetchall()

    def list_patients(self, include_demo=False):
        with self.connection() as connection:
            return connection.execute(
                """
                SELECT u.user_id, u.name, u.email, p.phone, p.date_of_birth,
                       p.emergency_contact_name, p.emergency_contact_phone,
                       CASE WHEN email LIKE 'demo-patient-%@example.invalid'
                            THEN 1 ELSE 0 END AS is_demo
                FROM users u
                LEFT JOIN patient_profiles p ON p.patient_id = u.user_id
                WHERE u.role = 'patient'
                  AND (? OR u.email NOT LIKE 'demo-patient-%@example.invalid')
                ORDER BY u.name
                """,
                (int(include_demo),),
            ).fetchall()

    def get_patient_profile(self, patient_id):
        with self.connection() as connection:
            profile = connection.execute(
                """
                SELECT u.user_id, u.name, u.email, p.phone, p.date_of_birth,
                       p.emergency_contact_name, p.emergency_contact_phone
                FROM users u
                LEFT JOIN patient_profiles p ON p.patient_id = u.user_id
                WHERE u.user_id = ? AND u.role = 'patient'
                """,
                (patient_id,),
            ).fetchone()
        if profile is None:
            raise ClinicError("Patient ID not found.")
        return dict(profile)

    def update_patient_profile(self, patient_id, details, actor):
        actor_role = actor.get("role")
        actor_id = actor.get("user_id")
        if actor_role == "patient" and actor_id != patient_id:
            raise ClinicError("A patient can update only their own contact details.")
        if actor_role not in ("patient", "receptionist"):
            raise ClinicError("This role is not allowed to update patient contact details.")
        profile = self._validate_patient_details(details, require_phone=True)
        with self.connection() as connection:
            self._require_role(connection, patient_id, "patient")
            if actor_role == "receptionist":
                self._require_role(connection, actor_id, "receptionist")
            connection.execute(
                """
                INSERT INTO patient_profiles (
                    patient_id, phone, date_of_birth,
                    emergency_contact_name, emergency_contact_phone
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(patient_id) DO UPDATE SET
                    phone = excluded.phone,
                    date_of_birth = excluded.date_of_birth,
                    emergency_contact_name = excluded.emergency_contact_name,
                    emergency_contact_phone = excluded.emergency_contact_phone
                """,
                (
                    patient_id,
                    profile["phone"],
                    profile["date_of_birth"],
                    profile["emergency_contact_name"],
                    profile["emergency_contact_phone"],
                ),
            )

    @staticmethod
    def _validate_patient_details(details, require_phone=False):
        phone = (details.get("phone") or "").strip()
        if require_phone and not phone:
            raise ClinicError("Enter the patient's phone number.")
        if phone and (
            not re.fullmatch(r"[+0-9(). -]{7,24}", phone)
            or sum(character.isdigit() for character in phone) < 7
        ):
            raise ClinicError("Enter a valid phone number.")
        date_of_birth = (details.get("date_of_birth") or "").strip()
        if date_of_birth:
            parsed_birth_date = parse_date(date_of_birth)
            if parsed_birth_date > date.today():
                raise ClinicError("Date of birth cannot be in the future.")
            today = date.today()
            try:
                earliest_birth_date = today.replace(year=today.year - 120)
            except ValueError:
                earliest_birth_date = today.replace(year=today.year - 120, day=28)
            if parsed_birth_date < earliest_birth_date:
                raise ClinicError("Enter a valid date of birth.")
            date_of_birth = parsed_birth_date.isoformat()
        emergency_name = (details.get("emergency_contact_name") or "").strip()
        emergency_phone = (details.get("emergency_contact_phone") or "").strip()
        if bool(emergency_name) != bool(emergency_phone):
            raise ClinicError("Enter both emergency contact name and phone, or leave both blank.")
        if emergency_name and len(emergency_name) > 120:
            raise ClinicError("Emergency contact name cannot exceed 120 characters.")
        if emergency_phone and (
            not re.fullmatch(r"[+0-9(). -]{7,24}", emergency_phone)
            or sum(character.isdigit() for character in emergency_phone) < 7
        ):
            raise ClinicError("Enter a valid emergency contact phone number.")
        return {
            "phone": phone,
            "date_of_birth": date_of_birth,
            "emergency_contact_name": emergency_name,
            "emergency_contact_phone": emergency_phone,
        }

    def set_working_hours(self, doctor_id, weekday, start, end):
        if weekday not in range(7):
            raise ClinicError("Invalid weekday selection.")
        start_time, end_time = parse_time(start), parse_time(end)
        if start_time >= end_time:
            raise ClinicError("Closing time must be after opening time.")
        with self.connection() as connection:
            self._require_role(connection, doctor_id, "doctor")
            connection.execute(
                """
                INSERT INTO working_hours (doctor_id, weekday, start_time, end_time)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(doctor_id, weekday) DO UPDATE SET
                    start_time = excluded.start_time, end_time = excluded.end_time
                """,
                (doctor_id, weekday, start_time.strftime("%H:%M"), end_time.strftime("%H:%M")),
            )

    def add_break(self, doctor_id, weekday, start, end):
        start_time, end_time = parse_time(start), parse_time(end)
        if start_time >= end_time:
            raise ClinicError("Break end time must be after its start time.")
        with self.connection() as connection:
            self._require_role(connection, doctor_id, "doctor")
            hours = connection.execute(
                """
                SELECT start_time, end_time FROM working_hours
                WHERE doctor_id = ? AND weekday = ?
                """,
                (doctor_id, weekday),
            ).fetchone()
            if hours is None:
                raise ClinicError("Set working hours for this day first.")
            if start < hours["start_time"] or end > hours["end_time"]:
                raise ClinicError("The break must be within working hours.")
            overlaps = connection.execute(
                """
                SELECT 1 FROM breaks
                WHERE doctor_id = ? AND weekday = ?
                  AND ? < end_time AND start_time < ?
                """,
                (doctor_id, weekday, start, end),
            ).fetchone()
            if overlaps:
                raise ClinicError("This break overlaps another break.")
            connection.execute(
                """
                INSERT INTO breaks (doctor_id, weekday, start_time, end_time)
                VALUES (?, ?, ?, ?)
                """,
                (doctor_id, weekday, start, end),
            )

    def mark_day_off(self, doctor_id, off_date, reason=""):
        parsed_date = parse_date(off_date)
        if parsed_date < date.today():
            raise ClinicError("A past date cannot be marked as a day off.")
        with self.connection() as connection:
            self._require_role(connection, doctor_id, "doctor")
            existing = connection.execute(
                """
                SELECT appointment_id FROM appointments
                WHERE doctor_id = ? AND appointment_date = ? AND status = 'active'
                """,
                (doctor_id, parsed_date.isoformat()),
            ).fetchall()
            if existing:
                ids = ", ".join(str(row["appointment_id"]) for row in existing)
                raise ClinicError(
                    "There are active appointments on this date (IDs: "
                    + ids
                    + "). Handle them first; the day off was not added."
                )
            connection.execute(
                """
                INSERT INTO days_off (doctor_id, off_date, reason)
                VALUES (?, ?, ?)
                ON CONFLICT(doctor_id, off_date) DO UPDATE SET reason = excluded.reason
                """,
                (doctor_id, parsed_date.isoformat(), reason.strip()),
            )

    def get_schedule(self, doctor_id):
        with self.connection() as connection:
            self._require_role(connection, doctor_id, "doctor")
            hours = connection.execute(
                """
                SELECT weekday, start_time, end_time FROM working_hours
                WHERE doctor_id = ? ORDER BY weekday
                """,
                (doctor_id,),
            ).fetchall()
            breaks = connection.execute(
                """
                SELECT weekday, start_time, end_time FROM breaks
                WHERE doctor_id = ? ORDER BY weekday, start_time
                """,
                (doctor_id,),
            ).fetchall()
        return hours, breaks

    def available_intervals(self, doctor_id, appointment_date, duration_minutes):
        day = parse_date(appointment_date)
        duration = self._validate_duration(duration_minutes)
        if day < date.today():
            raise ClinicError("Availability cannot be checked for a past date.")
        with self.connection() as connection:
            self._require_active_doctor(connection, doctor_id)
            if connection.execute(
                "SELECT 1 FROM days_off WHERE doctor_id = ? AND off_date = ?",
                (doctor_id, day.isoformat()),
            ).fetchone():
                return []
            hours, busy = self._schedule_and_busy(connection, doctor_id, day)
        if hours is None:
            raise ClinicError("The doctor has no schedule set for this weekday.")
        gaps = []
        cutoff = None
        if day == date.today():
            now = datetime.now()
            cutoff_datetime = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
            if cutoff_datetime.date() > day:
                return gaps
            cutoff = cutoff_datetime.time()
        for start, end in self._free_gaps(hours, busy):
            if cutoff is not None:
                if end <= cutoff:
                    continue
                start = max(start, cutoff)
            if (datetime.combine(day, end) - datetime.combine(day, start)).total_seconds() >= duration * 60:
                gaps.append((start.strftime("%H:%M"), end.strftime("%H:%M")))
        return gaps

    def get_day_availability(self, doctor_id, appointment_date, duration_minutes):
        day = parse_date(appointment_date)
        duration = self._validate_duration(duration_minutes)
        if day < date.today():
            raise ClinicError("Availability cannot be checked for a past date.")
        with self.connection() as connection:
            self._require_role(connection, doctor_id, "doctor")
            doctor = connection.execute(
                """
                SELECT u.is_blocked, p.is_listed
                FROM users u JOIN doctor_profiles p ON p.doctor_id = u.user_id
                WHERE u.user_id = ?
                """,
                (doctor_id,),
            ).fetchone()
            hours, busy = self._schedule_and_busy(connection, doctor_id, day)
            off = connection.execute(
                "SELECT reason FROM days_off WHERE doctor_id = ? AND off_date = ?",
                (doctor_id, day.isoformat()),
            ).fetchone()
            breaks = connection.execute(
                """
                SELECT start_time, end_time FROM breaks
                WHERE doctor_id = ? AND weekday = ? ORDER BY start_time
                """,
                (doctor_id, day.weekday()),
            ).fetchall()

        if doctor["is_blocked"] or not doctor["is_listed"]:
            reason = "This doctor is not accepting appointments."
        elif off:
            reason = off["reason"] or "The doctor is off on this date."
        elif hours is None:
            reason = "No working hours are set for this weekday."
        else:
            reason = ""

        available = []
        if not reason:
            cutoff = None
            if day == date.today():
                now = datetime.now()
                cutoff_datetime = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
                if cutoff_datetime.date() > day:
                    return {
                        "working_hours": (
                            (hours[0].strftime("%H:%M"), hours[1].strftime("%H:%M"))
                            if hours
                            else None
                        ),
                        "breaks": [
                            (item["start_time"], item["end_time"]) for item in breaks
                        ],
                        "available": [],
                        "reason": "No remaining appointments are available today.",
                    }
                cutoff = cutoff_datetime.time()
            for start, end in self._free_gaps(hours, busy):
                if cutoff is not None:
                    if end <= cutoff:
                        continue
                    start = max(start, cutoff)
                if (
                    datetime.combine(day, end) - datetime.combine(day, start)
                ).total_seconds() >= duration * 60:
                    available.append((start.strftime("%H:%M"), end.strftime("%H:%M")))

        return {
            "working_hours": (
                (hours[0].strftime("%H:%M"), hours[1].strftime("%H:%M"))
                if hours
                else None
            ),
            "breaks": [
                (item["start_time"], item["end_time"]) for item in breaks
            ],
            "available": available,
            "reason": reason,
        }

    def book(self, doctor_id, patient_id, appointment_date, start, duration_minutes, booked_by):
        if booked_by not in ("patient", "receptionist"):
            raise ClinicError("Invalid booking role.")
        day = parse_date(appointment_date)
        start_time = parse_time(start)
        duration = self._validate_duration(duration_minutes)
        end_time = self._appointment_end(day, start_time, duration)
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_active_doctor(connection, doctor_id)
            self._require_role(connection, patient_id, "patient")
            self._validate_slot(
                connection, doctor_id, patient_id, day, start_time, end_time
            )
            doctor_profile = connection.execute(
                "SELECT consultation_fee_pkr FROM doctor_profiles WHERE doctor_id = ?",
                (doctor_id,),
            ).fetchone()
            if doctor_profile is None:
                raise ClinicError("The doctor profile is incomplete.")
            cursor = connection.execute(
                """
                INSERT INTO appointments
                    (doctor_id, patient_id, appointment_date, start_time, end_time,
                     duration_minutes, booked_by, created_at, fee_pkr)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doctor_id,
                    patient_id,
                    day.isoformat(),
                    start_time.strftime("%H:%M"),
                    end_time.strftime("%H:%M"),
                    duration,
                    booked_by,
                    datetime.now().isoformat(timespec="seconds"),
                    doctor_profile["consultation_fee_pkr"],
                ),
            )
            return cursor.lastrowid

    def cancel(self, appointment_id, actor):
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            appointment = connection.execute(
                "SELECT * FROM appointments WHERE appointment_id = ?",
                (appointment_id,),
            ).fetchone()
            if appointment is None:
                raise ClinicError("Appointment ID not found.")
            if appointment["status"] != "active":
                raise ClinicError("This appointment has already been cancelled.")
            self._check_appointment_owner(appointment, actor)
            starts_at = datetime.combine(
                date.fromisoformat(appointment["appointment_date"]),
                time.fromisoformat(appointment["start_time"]),
            )
            if starts_at - datetime.now() < timedelta(hours=2):
                raise ClinicError(
                    "Appointments must be cancelled at least 2 hours in advance."
                )
            connection.execute(
                "UPDATE appointments SET status = 'cancelled' WHERE appointment_id = ?",
                (appointment_id,),
            )
            connection.execute(
                """
                UPDATE queue_entries SET status = 'skipped'
                WHERE appointment_id = ? AND status IN ('waiting', 'called')
                """,
                (appointment_id,),
            )

    def reschedule(self, appointment_id, actor, appointment_date, start, duration_minutes):
        day = parse_date(appointment_date)
        start_time = parse_time(start)
        duration = self._validate_duration(duration_minutes)
        end_time = self._appointment_end(day, start_time, duration)
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            appointment = connection.execute(
                "SELECT * FROM appointments WHERE appointment_id = ?",
                (appointment_id,),
            ).fetchone()
            if appointment is None:
                raise ClinicError("Appointment ID not found.")
            if appointment["status"] != "active":
                raise ClinicError("A cancelled appointment cannot be rescheduled.")
            self._check_appointment_owner(appointment, actor)
            self._require_active_doctor(connection, appointment["doctor_id"])
            self._validate_slot(
                connection,
                appointment["doctor_id"],
                appointment["patient_id"],
                day,
                start_time,
                end_time,
                exclude_appointment_id=appointment_id,
            )
            connection.execute(
                """
                UPDATE queue_entries SET status = 'skipped'
                WHERE appointment_id = ? AND queue_date != ?
                  AND status IN ('waiting', 'called')
                """,
                (appointment_id, day.isoformat()),
            )
            connection.execute(
                """
                UPDATE appointments
                SET appointment_date = ?, start_time = ?, end_time = ?,
                    duration_minutes = ?
                WHERE appointment_id = ?
                """,
                (
                    day.isoformat(),
                    start_time.strftime("%H:%M"),
                    end_time.strftime("%H:%M"),
                    duration,
                    appointment_id,
                ),
            )

    def mark_no_show(self, appointment_id, actor):
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            appointment = connection.execute(
                "SELECT * FROM appointments WHERE appointment_id = ?",
                (appointment_id,),
            ).fetchone()
            if appointment is None:
                raise ClinicError("Appointment ID not found.")
            if appointment["status"] != "active":
                raise ClinicError("Only an active appointment can be marked as no-show.")

            role = actor.get("role")
            user_id = actor.get("user_id")
            if role == "doctor":
                if appointment["doctor_id"] != user_id:
                    raise ClinicError("A doctor can mark no-show only for their own appointments.")
            elif role == "receptionist":
                if user_id is not None:
                    receptionist = connection.execute(
                        "SELECT role FROM users WHERE user_id = ?", (user_id,)
                    ).fetchone()
                    if receptionist is None or receptionist["role"] != "receptionist":
                        raise ClinicError("Invalid receptionist account.")
            else:
                raise ClinicError("Only a doctor or receptionist can mark a no-show.")

            appointment_start = datetime.combine(
                date.fromisoformat(appointment["appointment_date"]),
                time.fromisoformat(appointment["start_time"]),
            )
            if appointment_start > datetime.now():
                raise ClinicError("A no-show can be marked only after the appointment start time.")

            connection.execute(
                "UPDATE appointments SET status = 'no_show' WHERE appointment_id = ?",
                (appointment_id,),
            )
            connection.execute(
                """
                UPDATE queue_entries SET status = 'skipped'
                WHERE appointment_id = ? AND status IN ('waiting', 'called')
                """,
                (appointment_id,),
            )

    def appointments_for_patient(self, patient_id):
        with self.connection() as connection:
            return connection.execute(
                """
                SELECT a.*, d.name AS doctor_name, p.name AS patient_name,
                       COALESCE(t.amount_paid, 0) AS amount_paid_pkr,
                       COALESCE(t.amount_refunded, 0) AS amount_refunded_pkr
                FROM appointments a
                JOIN users d ON d.user_id = a.doctor_id
                JOIN users p ON p.user_id = a.patient_id
                LEFT JOIN (
                    SELECT appointment_id,
                           SUM(CASE WHEN transaction_type = 'payment' THEN amount_pkr ELSE 0 END) AS amount_paid,
                           SUM(CASE WHEN transaction_type = 'refund' THEN amount_pkr ELSE 0 END) AS amount_refunded
                    FROM financial_transactions
                    GROUP BY appointment_id
                ) t ON t.appointment_id = a.appointment_id
                WHERE a.patient_id = ? ORDER BY a.appointment_date, a.start_time
                """,
                (patient_id,),
            ).fetchall()

    def appointments_for_doctor(self, doctor_id, appointment_date):
        day = parse_date(appointment_date)
        with self.connection() as connection:
            self._require_role(connection, doctor_id, "doctor")
            return connection.execute(
                """
                SELECT a.*, d.name AS doctor_name, p.name AS patient_name
                FROM appointments a
                JOIN users d ON d.user_id = a.doctor_id
                JOIN users p ON p.user_id = a.patient_id
                WHERE a.doctor_id = ? AND a.appointment_date = ?
                ORDER BY a.start_time
                """,
                (doctor_id, day.isoformat()),
            ).fetchall()

    def appointments_for_receptionist(self, appointment_date=None):
        query = """
            SELECT a.*, d.name AS doctor_name, p.name AS patient_name,
                   COALESCE(t.amount_paid, 0) AS amount_paid_pkr,
                   COALESCE(t.amount_refunded, 0) AS amount_refunded_pkr
            FROM appointments a
            JOIN users d ON d.user_id = a.doctor_id
            JOIN users p ON p.user_id = a.patient_id
            LEFT JOIN (
                SELECT appointment_id,
                       SUM(CASE WHEN transaction_type = 'payment' THEN amount_pkr ELSE 0 END) AS amount_paid,
                       SUM(CASE WHEN transaction_type = 'refund' THEN amount_pkr ELSE 0 END) AS amount_refunded
                FROM financial_transactions
                GROUP BY appointment_id
            ) t ON t.appointment_id = a.appointment_id
        """
        params = ()
        if appointment_date:
            day = parse_date(appointment_date)
            query += " WHERE a.appointment_date = ?"
            params = (day.isoformat(),)
        query += " ORDER BY a.appointment_date DESC, a.start_time"
        with self.connection() as connection:
            return connection.execute(query, params).fetchall()

    def upcoming_appointments_for_patient(self, patient_id, limit=3):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
            raise ClinicError("Upcoming appointment limit must be between 1 and 10.")
        now = datetime.now()
        with self.connection() as connection:
            self._require_role(connection, patient_id, "patient")
            return connection.execute(
                """
                SELECT a.appointment_id, a.appointment_date, a.start_time,
                       a.end_time, a.duration_minutes, d.name AS doctor_name,
                       p.specialty
                FROM appointments a
                JOIN users d ON d.user_id = a.doctor_id
                LEFT JOIN doctor_profiles p ON p.doctor_id = a.doctor_id
                WHERE a.patient_id = ? AND a.status = 'active'
                  AND (
                      a.appointment_date > ?
                      OR (a.appointment_date = ? AND a.start_time >= ?)
                  )
                ORDER BY a.appointment_date, a.start_time
                LIMIT ?
                """,
                (
                    patient_id,
                    date.today().isoformat(),
                    date.today().isoformat(),
                    now.strftime("%H:%M"),
                    limit,
                ),
            ).fetchall()

    def clinical_appointments_for_doctor(self, doctor_id):
        today = date.today().isoformat()
        now_time = datetime.now().strftime("%H:%M")
        with self.connection() as connection:
            self._require_role(connection, doctor_id, "doctor")
            return connection.execute(
                """
                SELECT a.appointment_id, a.appointment_date, a.start_time,
                       a.end_time, p.user_id AS patient_id, p.name AS patient_name
                FROM appointments a
                JOIN users p ON p.user_id = a.patient_id
                WHERE a.doctor_id = ? AND a.status = 'active'
                  AND (
                      a.appointment_date < ?
                      OR (a.appointment_date = ? AND a.start_time <= ?)
                  )
                ORDER BY a.appointment_date DESC, a.start_time DESC
                LIMIT 50
                """,
                (doctor_id, today, today, now_time),
            ).fetchall()

    def create_clinical_record(
        self, doctor_id, appointment_id, record_type, title, details, follow_up_date=""
    ):
        allowed_types = ("visit_note", "prescription", "lab_order", "follow_up")
        if record_type not in allowed_types:
            raise ClinicError("Choose a valid clinical record type.")
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
            raise ClinicError("The record title must be between 1 and 120 characters.")
        if not isinstance(details, str) or not 1 <= len(details.strip()) <= 4000:
            raise ClinicError("Record details must be between 1 and 4,000 characters.")
        title, details = title.strip(), details.strip()
        normalized_follow_up = ""
        if follow_up_date:
            normalized_follow_up = parse_date(follow_up_date).isoformat()
            if normalized_follow_up < date.today().isoformat():
                raise ClinicError("A follow-up date cannot be in the past.")
        if record_type == "follow_up" and not normalized_follow_up:
            raise ClinicError("Choose a date for the follow-up.")

        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_role(connection, doctor_id, "doctor")
            appointment = connection.execute(
                """
                SELECT patient_id, appointment_date, start_time, status
                FROM appointments
                WHERE appointment_id = ? AND doctor_id = ?
                """,
                (appointment_id, doctor_id),
            ).fetchone()
            if appointment is None:
                raise ClinicError("This appointment is not assigned to your account.")
            if appointment["status"] != "active":
                raise ClinicError("Clinical records cannot be added to a cancelled or missed visit.")
            starts_at = datetime.combine(
                date.fromisoformat(appointment["appointment_date"]),
                time.fromisoformat(appointment["start_time"]),
            )
            if starts_at > datetime.now():
                raise ClinicError("Clinical records can be added after the appointment begins.")
            cursor = connection.execute(
                """
                INSERT INTO clinical_records (
                    appointment_id, doctor_id, patient_id, record_type,
                    title, details, follow_up_date, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    appointment_id,
                    doctor_id,
                    appointment["patient_id"],
                    record_type,
                    title,
                    details,
                    normalized_follow_up,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            return cursor.lastrowid

    def clinical_records_for_user(self, user_id, role, limit=100):
        if role not in ("doctor", "patient"):
            raise ClinicError("Clinical records are available only to the patient and treating doctor.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ClinicError("Clinical record limit must be between 1 and 500.")
        with self.connection() as connection:
            self._require_role(connection, user_id, role)
            owner_column = "doctor_id" if role == "doctor" else "patient_id"
            return connection.execute(
                f"""
                SELECT r.*, d.name AS doctor_name, p.name AS patient_name,
                       a.appointment_date, a.start_time
                FROM clinical_records r
                JOIN appointments a ON a.appointment_id = r.appointment_id
                JOIN users d ON d.user_id = r.doctor_id
                JOIN users p ON p.user_id = r.patient_id
                WHERE r.{owner_column} = ?
                ORDER BY r.created_at DESC, r.record_id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()

    def clinical_record(self, record_id, actor):
        if not isinstance(actor, dict) or actor.get("role") not in ("doctor", "patient"):
            raise ClinicError("Clinical records are not available for this account.")
        role = actor["role"]
        user_id = actor.get("user_id")
        owner_column = "doctor_id" if role == "doctor" else "patient_id"
        with self.connection() as connection:
            self._require_role(connection, user_id, role)
            record = connection.execute(
                f"""
                SELECT r.*, d.name AS doctor_name, p.name AS patient_name,
                       a.appointment_date, a.start_time
                FROM clinical_records r
                JOIN appointments a ON a.appointment_id = r.appointment_id
                JOIN users d ON d.user_id = r.doctor_id
                JOIN users p ON p.user_id = r.patient_id
                WHERE r.record_id = ? AND r.{owner_column} = ?
                """,
                (record_id, user_id),
            ).fetchone()
        if record is None:
            raise ClinicError("Clinical record not found.")
        return dict(record)

    def check_in_appointment(self, appointment_id, actor):
        today = date.today().isoformat()
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_receptionist_actor(connection, actor)
            appointment = connection.execute(
                """
                SELECT appointment_date, status FROM appointments
                WHERE appointment_id = ?
                """,
                (appointment_id,),
            ).fetchone()
            if appointment is None:
                raise ClinicError("Appointment ID not found.")
            if appointment["appointment_date"] != today or appointment["status"] != "active":
                raise ClinicError("Only active appointments scheduled for today can be checked in.")
            existing = connection.execute(
                """
                SELECT token_number, status FROM queue_entries
                WHERE appointment_id = ? AND queue_date = ?
                """,
                (appointment_id, today),
            ).fetchone()
            if existing is not None:
                if existing["status"] in ("waiting", "called"):
                    return existing["token_number"]
                raise ClinicError("This appointment already has a completed queue entry.")
            token_number = connection.execute(
                """
                SELECT COALESCE(MAX(token_number), 0) + 1
                FROM queue_entries WHERE queue_date = ?
                """,
                (today,),
            ).fetchone()[0]
            connection.execute(
                """
                INSERT INTO queue_entries (
                    appointment_id, queue_date, token_number, status, checked_in_at
                ) VALUES (?, ?, ?, 'waiting', ?)
                """,
                (
                    appointment_id,
                    today,
                    token_number,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            return token_number

    def update_queue_status(self, entry_id, status, actor):
        transitions = {
            "waiting": ("called", "skipped"),
            "called": ("completed", "skipped"),
        }
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_receptionist_actor(connection, actor)
            entry = connection.execute(
                "SELECT status FROM queue_entries WHERE entry_id = ?",
                (entry_id,),
            ).fetchone()
            if entry is None:
                raise ClinicError("Queue entry not found.")
            if status not in transitions.get(entry["status"], ()):
                raise ClinicError("That queue status transition is not allowed.")
            connection.execute(
                "UPDATE queue_entries SET status = ? WHERE entry_id = ?",
                (status, entry_id),
            )

    def queue_entries_for_date(self, queue_date):
        day = parse_date(queue_date).isoformat()
        with self.connection() as connection:
            return connection.execute(
                """
                SELECT q.entry_id, q.token_number, q.status, q.checked_in_at,
                       a.appointment_id, a.start_time, a.end_time,
                       p.name AS patient_name, d.name AS doctor_name
                FROM queue_entries q
                JOIN appointments a ON a.appointment_id = q.appointment_id
                JOIN users p ON p.user_id = a.patient_id
                JOIN users d ON d.user_id = a.doctor_id
                WHERE q.queue_date = ?
                ORDER BY q.token_number
                """,
                (day,),
            ).fetchall()

    def appointments_not_checked_in(self, appointment_date):
        day = parse_date(appointment_date).isoformat()
        with self.connection() as connection:
            return connection.execute(
                """
                SELECT a.appointment_id, a.start_time, p.name AS patient_name,
                       d.name AS doctor_name
                FROM appointments a
                JOIN users p ON p.user_id = a.patient_id
                JOIN users d ON d.user_id = a.doctor_id
                WHERE a.appointment_date = ? AND a.status = 'active'
                  AND NOT EXISTS (
                      SELECT 1 FROM queue_entries q
                      WHERE q.appointment_id = a.appointment_id
                        AND q.queue_date = a.appointment_date
                  )
                ORDER BY a.start_time
                """,
                (day,),
            ).fetchall()

    def operational_summary(self, report_date):
        parsed_date = parse_date(report_date)
        month_prefix = parsed_date.strftime("%Y-%m")
        with self.connection() as connection:
            statuses = {
                row["status"]: row["total"]
                for row in connection.execute(
                    """
                    SELECT status, COUNT(*) AS total
                    FROM appointments
                    WHERE substr(appointment_date, 1, 7) = ?
                    GROUP BY status
                    """,
                    (month_prefix,),
                )
            }
            doctors = connection.execute(
                """
                SELECT u.user_id, u.name, COUNT(a.appointment_id) AS appointment_count
                FROM users u
                LEFT JOIN appointments a
                  ON a.doctor_id = u.user_id
                 AND substr(a.appointment_date, 1, 7) = ?
                WHERE u.role = 'doctor'
                GROUP BY u.user_id, u.name
                ORDER BY appointment_count DESC, u.name
                """,
                (month_prefix,),
            ).fetchall()
            queue_statuses = {
                row["status"]: row["total"]
                for row in connection.execute(
                    """
                    SELECT status, COUNT(*) AS total
                    FROM queue_entries WHERE queue_date = ?
                    GROUP BY status
                    """,
                    (parsed_date.isoformat(),),
                )
            }
        finance = self.financial_summary(parsed_date.isoformat(), "month")
        return {
            "report_date": parsed_date.isoformat(),
            "month": month_prefix,
            "appointment_total": sum(statuses.values()),
            "appointment_statuses": statuses,
            "doctors": doctors,
            "queue_statuses": queue_statuses,
            "payments_pkr": finance["gross_payments_pkr"],
            "refunds_pkr": finance["refunds_pkr"],
            "expenses_pkr": finance["expenses_pkr"],
            "operating_balance_pkr": finance["operating_balance_pkr"],
        }

    def appointment_invoice(self, appointment_id, actor):
        if not isinstance(actor, dict):
            raise ClinicError("A signed-in patient or receptionist is required.")
        with self.connection() as connection:
            invoice = connection.execute(
                """
                SELECT a.*, d.name AS doctor_name, p.name AS patient_name,
                       p.email AS patient_email,
                       COALESCE(SUM(CASE WHEN t.transaction_type = 'payment'
                                         THEN t.amount_pkr ELSE 0 END), 0) AS paid_pkr,
                       COALESCE(SUM(CASE WHEN t.transaction_type = 'refund'
                                         THEN t.amount_pkr ELSE 0 END), 0) AS refunded_pkr
                FROM appointments a
                JOIN users d ON d.user_id = a.doctor_id
                JOIN users p ON p.user_id = a.patient_id
                LEFT JOIN financial_transactions t
                  ON t.appointment_id = a.appointment_id
                WHERE a.appointment_id = ?
                GROUP BY a.appointment_id
                """,
                (appointment_id,),
            ).fetchone()
            if invoice is None:
                raise ClinicError("Invoice not found.")
            if actor.get("role") == "patient":
                self._require_role(connection, actor.get("user_id"), "patient")
                if invoice["patient_id"] != actor.get("user_id"):
                    raise ClinicError("You can view invoices only for your own appointments.")
            elif actor.get("role") == "receptionist":
                self._require_receptionist_actor(connection, actor)
            else:
                raise ClinicError("Only the patient or reception can view this invoice.")
            transactions = connection.execute(
                """
                SELECT transaction_type, amount_pkr, payment_method,
                       external_reference, created_at
                FROM financial_transactions
                WHERE appointment_id = ?
                ORDER BY transaction_id
                """,
                (appointment_id,),
            ).fetchall()
        return {"appointment": dict(invoice), "transactions": transactions}

    def appointments_for_finance(self):
        with self.connection() as connection:
            return connection.execute(
                """
                SELECT a.appointment_id, a.appointment_date, a.start_time, a.status,
                       a.fee_pkr, d.name AS doctor_name, p.name AS patient_name,
                       COALESCE(t.amount_paid, 0) AS amount_paid_pkr,
                       COALESCE(t.amount_refunded, 0) AS amount_refunded_pkr
                FROM appointments a
                JOIN users d ON d.user_id = a.doctor_id
                JOIN users p ON p.user_id = a.patient_id
                LEFT JOIN (
                    SELECT appointment_id,
                           SUM(CASE WHEN transaction_type = 'payment' THEN amount_pkr ELSE 0 END) AS amount_paid,
                           SUM(CASE WHEN transaction_type = 'refund' THEN amount_pkr ELSE 0 END) AS amount_refunded
                    FROM financial_transactions
                    GROUP BY appointment_id
                ) t ON t.appointment_id = a.appointment_id
                WHERE (
                    a.status IN ('active', 'no_show') AND
                    a.fee_pkr > COALESCE(t.amount_paid, 0)
                ) OR (
                    a.status = 'cancelled' AND
                    COALESCE(t.amount_paid, 0) > COALESCE(t.amount_refunded, 0)
                )
                ORDER BY a.appointment_date DESC, a.start_time DESC
                """
            ).fetchall()

    def record_payment(
        self,
        appointment_id,
        amount_pkr,
        payment_method,
        external_reference,
        note,
        actor,
        request_key=None,
    ):
        amount = self._validate_money_amount(amount_pkr)
        method = self._validate_payment_method(payment_method)
        reference = self._validate_financial_text(
            external_reference, "Payment reference", 100
        )
        note = self._validate_financial_text(note, "Payment note", 500)
        request_key = self._validate_request_key(request_key)
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_receptionist_actor(connection, actor)
            appointment = connection.execute(
                """
                SELECT appointment_id, status, fee_pkr
                FROM appointments WHERE appointment_id = ?
                """,
                (appointment_id,),
            ).fetchone()
            if appointment is None:
                raise ClinicError("Appointment ID not found.")
            if appointment["status"] == "cancelled":
                raise ClinicError("A cancelled appointment cannot receive a payment.")
            paid = connection.execute(
                """
                SELECT COALESCE(SUM(amount_pkr), 0) AS total
                FROM financial_transactions
                WHERE appointment_id = ? AND transaction_type = 'payment'
                """,
                (appointment_id,),
            ).fetchone()["total"]
            due = appointment["fee_pkr"] - paid
            if due <= 0:
                raise ClinicError("This appointment has no remaining balance due.")
            if amount > due:
                raise ClinicError(
                    f"Payment exceeds the outstanding balance of PKR {due:,}."
                )
            return self._insert_financial_transaction(
                connection,
                "payment",
                appointment_id,
                amount,
                method,
                "Appointment payment",
                note,
                reference,
                actor["user_id"],
                request_key,
            )

    def record_refund(
        self,
        appointment_id,
        amount_pkr,
        payment_method,
        external_reference,
        note,
        actor,
        request_key=None,
    ):
        amount = self._validate_money_amount(amount_pkr)
        method = self._validate_payment_method(payment_method)
        reference = self._validate_financial_text(
            external_reference, "Refund reference", 100
        )
        note = self._validate_financial_text(note, "Refund note", 500)
        request_key = self._validate_request_key(request_key)
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_receptionist_actor(connection, actor)
            appointment = connection.execute(
                "SELECT status FROM appointments WHERE appointment_id = ?",
                (appointment_id,),
            ).fetchone()
            if appointment is None:
                raise ClinicError("Appointment ID not found.")
            if appointment["status"] != "cancelled":
                raise ClinicError("Refunds can be recorded only for cancelled appointments.")
            totals = connection.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN transaction_type = 'payment' THEN amount_pkr ELSE 0 END), 0) AS paid,
                    COALESCE(SUM(CASE WHEN transaction_type = 'refund' THEN amount_pkr ELSE 0 END), 0) AS refunded
                FROM financial_transactions WHERE appointment_id = ?
                """,
                (appointment_id,),
            ).fetchone()
            refundable = totals["paid"] - totals["refunded"]
            if refundable <= 0:
                raise ClinicError("This appointment has no refundable payment balance.")
            if amount > refundable:
                raise ClinicError(
                    f"Refund exceeds the refundable balance of PKR {refundable:,}."
                )
            return self._insert_financial_transaction(
                connection,
                "refund",
                appointment_id,
                amount,
                method,
                "Appointment refund",
                note,
                reference,
                actor["user_id"],
                request_key,
            )

    def record_expense(
        self,
        amount_pkr,
        category,
        payment_method,
        note,
        external_reference,
        actor,
        request_key=None,
    ):
        amount = self._validate_money_amount(amount_pkr)
        method = self._validate_payment_method(payment_method)
        category = self._validate_financial_text(category, "Expense category", 80)
        if not category:
            raise ClinicError("Enter an expense category.")
        note = self._validate_financial_text(note, "Expense note", 500)
        reference = self._validate_financial_text(
            external_reference, "Expense reference", 100
        )
        request_key = self._validate_request_key(request_key)
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._require_receptionist_actor(connection, actor)
            return self._insert_financial_transaction(
                connection,
                "expense",
                None,
                amount,
                method,
                category,
                note,
                reference,
                actor["user_id"],
                request_key,
            )

    def financial_summary(self, report_date, period):
        parsed_date = parse_date(report_date)
        if period not in ("day", "month"):
            raise ClinicError("Choose a daily or monthly report.")
        prefix = parsed_date.isoformat() if period == "day" else parsed_date.strftime("%Y-%m")
        with self.connection() as connection:
            totals = {
                row["transaction_type"]: row["total"]
                for row in connection.execute(
                    """
                    SELECT transaction_type, COALESCE(SUM(amount_pkr), 0) AS total
                    FROM financial_transactions
                    WHERE substr(created_at, 1, ?) = ?
                    GROUP BY transaction_type
                    """,
                    (len(prefix), prefix),
                )
            }
            transactions = connection.execute(
                """
                SELECT t.*, a.appointment_date, a.start_time,
                       patient.name AS patient_name,
                       doctor.name AS doctor_name,
                       staff.name AS recorded_by_name
                FROM financial_transactions t
                LEFT JOIN appointments a ON a.appointment_id = t.appointment_id
                LEFT JOIN users patient ON patient.user_id = a.patient_id
                LEFT JOIN users doctor ON doctor.user_id = a.doctor_id
                JOIN users staff ON staff.user_id = t.recorded_by
                WHERE substr(t.created_at, 1, ?) = ?
                ORDER BY t.created_at DESC, t.transaction_id DESC
                """,
                (len(prefix), prefix),
            ).fetchall()
            outstanding = connection.execute(
                """
                SELECT COALESCE(SUM(
                    CASE WHEN a.fee_pkr > COALESCE(paid.total, 0)
                    THEN a.fee_pkr - COALESCE(paid.total, 0) ELSE 0 END
                ), 0) AS total
                FROM appointments a
                LEFT JOIN (
                    SELECT appointment_id, SUM(amount_pkr) AS total
                    FROM financial_transactions
                    WHERE transaction_type = 'payment'
                    GROUP BY appointment_id
                ) paid ON paid.appointment_id = a.appointment_id
                WHERE a.status IN ('active', 'no_show')
                """
            ).fetchone()["total"]
        payments = totals.get("payment", 0)
        refunds = totals.get("refund", 0)
        expenses = totals.get("expense", 0)
        return {
            "period": period,
            "report_date": parsed_date.isoformat(),
            "gross_payments_pkr": payments,
            "refunds_pkr": refunds,
            "expenses_pkr": expenses,
            "net_collections_pkr": payments - refunds,
            "operating_balance_pkr": payments - refunds - expenses,
            "outstanding_pkr": outstanding,
            "transactions": transactions,
        }

    def financial_transaction(self, transaction_id):
        with self.connection() as connection:
            transaction = connection.execute(
                """
                SELECT t.*, a.appointment_date, a.start_time,
                       patient.name AS patient_name,
                       doctor.name AS doctor_name,
                       staff.name AS recorded_by_name
                FROM financial_transactions t
                LEFT JOIN appointments a ON a.appointment_id = t.appointment_id
                LEFT JOIN users patient ON patient.user_id = a.patient_id
                LEFT JOIN users doctor ON doctor.user_id = a.doctor_id
                JOIN users staff ON staff.user_id = t.recorded_by
                WHERE t.transaction_id = ?
                """,
                (transaction_id,),
            ).fetchone()
        if transaction is None:
            raise ClinicError("Financial transaction not found.")
        return dict(transaction)

    @staticmethod
    def _validate_money_amount(amount):
        if (
            isinstance(amount, bool)
            or not isinstance(amount, int)
            or amount <= 0
        ):
            raise ClinicError("Enter a positive whole-number amount in PKR.")
        return amount

    @staticmethod
    def _validate_payment_method(method):
        allowed_methods = ("cash", "easypaisa", "bank_transfer", "card", "other")
        if method not in allowed_methods:
            raise ClinicError("Choose a valid payment method.")
        return method

    @staticmethod
    def _validate_financial_text(value, label, maximum_length):
        cleaned = (value or "").strip()
        if len(cleaned) > maximum_length:
            raise ClinicError(f"{label} cannot exceed {maximum_length} characters.")
        return cleaned

    @staticmethod
    def _validate_request_key(request_key):
        if request_key is None:
            return secrets.token_urlsafe(24)
        if not isinstance(request_key, str) or not 16 <= len(request_key) <= 100:
            raise ClinicError("The payment form expired. Refresh and try again.")
        return request_key

    @staticmethod
    def _require_receptionist_actor(connection, actor):
        if not isinstance(actor, dict) or actor.get("role") != "receptionist":
            raise ClinicError("Only a receptionist can manage clinic finances.")
        receptionist = connection.execute(
            """
            SELECT role, is_blocked FROM users
            WHERE user_id = ?
            """,
            (actor.get("user_id"),),
        ).fetchone()
        if (
            receptionist is None
            or receptionist["role"] != "receptionist"
            or receptionist["is_blocked"]
        ):
            raise ClinicError("A valid active receptionist account is required.")

    @staticmethod
    def _insert_financial_transaction(
        connection,
        transaction_type,
        appointment_id,
        amount_pkr,
        payment_method,
        category,
        note,
        external_reference,
        recorded_by,
        request_key,
    ):
        try:
            cursor = connection.execute(
                """
                INSERT INTO financial_transactions (
                    transaction_type, appointment_id, amount_pkr, payment_method,
                    category, note, external_reference, recorded_by, created_at,
                    request_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    transaction_type,
                    appointment_id,
                    amount_pkr,
                    payment_method,
                    category,
                    note,
                    external_reference,
                    recorded_by,
                    datetime.now().isoformat(timespec="seconds"),
                    request_key,
                ),
            )
        except sqlite3.IntegrityError as error:
            if "request_key" in str(error):
                raise ClinicError(
                    "This form was already processed. Refresh before recording another transaction."
                )
            raise
        return cursor.lastrowid

    def _validate_slot(
        self,
        connection,
        doctor_id,
        patient_id,
        day,
        start,
        end,
        exclude_appointment_id=None,
    ):
        if day < date.today() or (
            day == date.today() and datetime.combine(day, start) <= datetime.now()
        ):
            raise ClinicError("An appointment cannot be booked in the past.")
        if connection.execute(
            "SELECT 1 FROM days_off WHERE doctor_id = ? AND off_date = ?",
            (doctor_id, day.isoformat()),
        ).fetchone():
            raise ClinicError("The doctor is unavailable on this date.")
        hours, busy = self._schedule_and_busy(connection, doctor_id, day, exclude_appointment_id)
        if hours is None:
            raise ClinicError("The doctor has no schedule set for this weekday.")
        if start < hours[0] or end > hours[1]:
            raise ClinicError("The appointment must be within the doctor's working hours.")
        start_text, end_text = start.strftime("%H:%M"), end.strftime("%H:%M")
        if any(start < busy_end and busy_start < end for busy_start, busy_end in busy):
            raise ClinicError("This time overlaps a doctor break or appointment.")
        patient_query = """
            SELECT 1 FROM appointments
            WHERE patient_id = ? AND appointment_date = ? AND status = 'active'
              AND start_time < ? AND ? < end_time
        """
        params = [patient_id, day.isoformat(), end_text, start_text]
        if exclude_appointment_id is not None:
            patient_query += " AND appointment_id != ?"
            params.append(exclude_appointment_id)
        if connection.execute(patient_query, params).fetchone():
            raise ClinicError("The patient has another overlapping appointment.")

    def _schedule_and_busy(self, connection, doctor_id, day, exclude_appointment_id=None):
        hours = connection.execute(
            """
            SELECT start_time, end_time FROM working_hours
            WHERE doctor_id = ? AND weekday = ?
            """,
            (doctor_id, day.weekday()),
        ).fetchone()
        if hours is None:
            return None, []
        busy_rows = connection.execute(
            """
            SELECT start_time, end_time FROM breaks
            WHERE doctor_id = ? AND weekday = ?
            UNION ALL
            SELECT start_time, end_time FROM appointments
            WHERE doctor_id = ? AND appointment_date = ? AND status = 'active'
              AND (? IS NULL OR appointment_id != ?)
            ORDER BY 1
            """,
            (
                doctor_id,
                day.weekday(),
                doctor_id,
                day.isoformat(),
                exclude_appointment_id,
                exclude_appointment_id,
            ),
        ).fetchall()
        return (
            (time.fromisoformat(hours["start_time"]), time.fromisoformat(hours["end_time"])),
            [(time.fromisoformat(row["start_time"]), time.fromisoformat(row["end_time"])) for row in busy_rows],
        )

    @staticmethod
    def _free_gaps(hours, busy):
        opening, closing = hours
        cursor = opening
        for busy_start, busy_end in sorted(busy):
            if busy_end <= opening or busy_start >= closing:
                continue
            if busy_start > cursor:
                yield cursor, min(busy_start, closing)
            cursor = max(cursor, busy_end)
            if cursor >= closing:
                return
        if cursor < closing:
            yield cursor, closing

    @staticmethod
    def _validate_duration(duration):
        if isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0:
            raise ClinicError("Duration must be a positive number of minutes.")
        return duration

    @staticmethod
    def _appointment_end(day, start_time, duration):
        end_at = datetime.combine(day, start_time) + timedelta(minutes=duration)
        if end_at.date() != day:
            raise ClinicError("An appointment must end on the same calendar day.")
        return end_at.time()

    @staticmethod
    def _require_role(connection, user_id, role):
        user = connection.execute(
            "SELECT role FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        if user is None or user["role"] != role:
            raise ClinicError("Invalid user ID or role.")

    @staticmethod
    def _require_active_doctor(connection, doctor_id):
        doctor = connection.execute(
            """
            SELECT u.role, u.is_blocked, p.is_listed, p.consultation_fee_pkr
            FROM users u
            LEFT JOIN doctor_profiles p ON p.doctor_id = u.user_id
            WHERE u.user_id = ?
            """,
            (doctor_id,),
        ).fetchone()
        if doctor is None or doctor["role"] != "doctor":
            raise ClinicError("Doctor ID not found.")
        if doctor["is_blocked"]:
            raise ClinicError("The doctor account is blocked; booking is not allowed.")
        if not doctor["is_listed"]:
            raise ClinicError("This doctor is not accepting appointments.")
        if doctor["consultation_fee_pkr"] <= 0:
            raise ClinicError("The doctor must set a consultation fee before accepting bookings.")

    @staticmethod
    def _check_appointment_owner(appointment, actor):
        if actor["role"] == "patient" and appointment["patient_id"] != actor["user_id"]:
            raise ClinicError("A patient can manage only their own appointments.")
        if actor["role"] not in ("patient", "receptionist"):
            raise ClinicError("This role is not allowed to manage appointments.")


def prompt_int(message):
    try:
        return int(input(message).strip())
    except ValueError:
        raise ClinicError("Enter a number.")


def ask_date():
    value = input("Date (YYYY-MM-DD): ").strip()
    parse_date(value)
    return value


def ask_time():
    value = input("Time (HH:MM, 24-hour): ").strip()
    parse_time(value)
    return value


def display_appointments(rows, show_doctor=False):
    if not rows:
        print("No appointments found.")
        return
    for row in rows:
        name_key = "doctor_name" if show_doctor else "patient_name"
        patient_or_doctor = row[name_key] if name_key in row.keys() else row["doctor_name"]
        print(
            f"ID {row['appointment_id']} | {row['appointment_date']} "
            f"{row['start_time']}-{row['end_time']} | {patient_or_doctor} "
            f"| {row['status']}"
        )


def doctor_menu(clinic, user):
    while True:
        print("\nDoctor menu: 1 Set schedule  2 Add break")
        print("3 Mark day off  4 View appointments")
        print("5 Mark no-show  6 Block/unblock receptionist  0 Logout")
        choice = input("Choice: ").strip()
        try:
            if choice == "1":
                for index, day in enumerate(WEEKDAYS):
                    print(f"{index}: {day}")
                weekday = prompt_int("Weekday number: ")
                start, end = ask_time(), ask_time()
                clinic.set_working_hours(user["user_id"], weekday, start, end)
                print("Working hours saved.")
            elif choice == "2":
                weekday = prompt_int("Weekday number (Monday=0): ")
                start, end = ask_time(), ask_time()
                clinic.add_break(user["user_id"], weekday, start, end)
                print("Break added.")
            elif choice == "3":
                day = ask_date()
                reason = input("Reason (optional): ")
                clinic.mark_day_off(user["user_id"], day, reason)
                print("Day off marked.")
            elif choice == "4":
                display_appointments(
                    clinic.appointments_for_doctor(user["user_id"], ask_date())
                )
            elif choice == "5":
                clinic.mark_no_show(prompt_int("Appointment ID: "), user)
                print("Appointment marked as no-show.")
            elif choice == "6":
                receptionists = clinic.list_receptionists()
                if not receptionists:
                    raise ClinicError("No receptionist account is registered.")
                for receptionist in receptionists:
                    status = "BLOCKED" if receptionist["is_blocked"] else "Active"
                    print(
                        f"ID {receptionist['user_id']} | "
                        f"{receptionist['name']} | {status}"
                    )
                receptionist_id = prompt_int("Receptionist ID: ")
                blocked = input("Block receptionist? (y/n): ").strip().lower() == "y"
                clinic.set_receptionist_blocked(receptionist_id, blocked)
                print("Receptionist account status updated.")
            elif choice == "0":
                return
            else:
                print("Invalid menu option.")
        except ClinicError as error:
            print("Error:", error)


def choose_doctor(clinic):
    doctors = clinic.list_doctors()
    if not doctors:
        raise ClinicError("No doctor is registered yet.")
    for doctor in doctors:
        status = "BLOCKED" if doctor["is_blocked"] else "Active"
        print(f"ID {doctor['user_id']} | {doctor['name']} | {status}")
    return prompt_int("Doctor ID: ")


def show_availability(clinic):
    doctor_id = choose_doctor(clinic)
    day = ask_date()
    duration = prompt_int("Appointment duration minutes: ")
    intervals = clinic.available_intervals(doctor_id, day, duration)
    if not intervals:
        print("No available interval matches the requested duration on this date.")
        return
    print("Available intervals:")
    for start, end in intervals:
        print(f"{start}-{end}")


def create_booking(clinic, user, receptionist=False):
    doctor_id = choose_doctor(clinic)
    if receptionist:
        patient_id = prompt_int("Patient ID: ")
    else:
        patient_id = user["user_id"]
    day, start = ask_date(), ask_time()
    duration = prompt_int("Duration minutes: ")
    appointment_id = clinic.book(
        doctor_id,
        patient_id,
        day,
        start,
        duration,
        "receptionist" if receptionist else "patient",
    )
    print(f"Booking successful. Appointment ID: {appointment_id}")


def manage_appointment(clinic, user, action):
    appointment_id = prompt_int("Appointment ID: ")
    if action == "cancel":
        clinic.cancel(appointment_id, user)
        print("Appointment cancelled.")
    else:
        day, start = ask_date(), ask_time()
        duration = prompt_int("New duration in minutes: ")
        clinic.reschedule(appointment_id, user, day, start, duration)
        print("Appointment rescheduled.")


def patient_menu(clinic, user):
    while True:
        print("\nPatient menu: 1 View doctors  2 Check availability")
        print("3 Online booking  4 My appointments  5 Cancel  6 Reschedule  0 Logout")
        choice = input("Choice: ").strip()
        try:
            if choice == "1":
                choose_doctor(clinic)
            elif choice == "2":
                show_availability(clinic)
            elif choice == "3":
                create_booking(clinic, user)
            elif choice == "4":
                display_appointments(
                    clinic.appointments_for_patient(user["user_id"]), show_doctor=True
                )
            elif choice == "5":
                manage_appointment(clinic, user, "cancel")
            elif choice == "6":
                manage_appointment(clinic, user, "reschedule")
            elif choice == "0":
                return
            else:
                print("Invalid menu option.")
        except ClinicError as error:
            print("Error:", error)


def receptionist_menu(clinic, user):
    while True:
        print("\nReception menu: 1 Doctors  2 Availability  3 Walk-in booking")
        print("4 Patient appointments  5 Cancel  6 Reschedule")
        print("7 Doctor block/unblock  8 Mark no-show  0 Logout")
        choice = input("Choice: ").strip()
        try:
            if choice == "1":
                choose_doctor(clinic)
            elif choice == "2":
                show_availability(clinic)
            elif choice == "3":
                create_booking(clinic, user, receptionist=True)
            elif choice == "4":
                patient_id = prompt_int("Patient ID: ")
                display_appointments(
                    clinic.appointments_for_patient(patient_id), show_doctor=True
                )
            elif choice == "5":
                manage_appointment(clinic, user, "cancel")
            elif choice == "6":
                manage_appointment(clinic, user, "reschedule")
            elif choice == "7":
                doctor_id = choose_doctor(clinic)
                blocked = input("Block doctor? (y/n): ").strip().lower() == "y"
                clinic.set_doctor_blocked(doctor_id, blocked)
                print("Doctor account status updated.")
            elif choice == "8":
                clinic.mark_no_show(prompt_int("Appointment ID: "), user)
                print("Appointment marked as no-show.")
            elif choice == "0":
                return
            else:
                print("Invalid menu option.")
        except ClinicError as error:
            print("Error:", error)


def main():
    clinic = Clinic()
    print("Doctor Appointment Booking System")
    while True:
        print("\n1 Patient signup  2 Doctor signup  3 Receptionist signup")
        print("4 Login  0 Exit")
        choice = input("Choice: ").strip()
        try:
            if choice in ("1", "2", "3"):
                name = input("Name: ")
                email = input("Email: ")
                password = input("Password (minimum 8 characters): ")
                role = {"1": "patient", "2": "doctor", "3": "receptionist"}[choice]
                user_id = clinic.register(role, name, email, password)
                print(f"{role.title()} account created. User ID: {user_id}")
                if role == "doctor":
                    print("Log in to set your working schedule.")
            elif choice == "4":
                email = input("Email: ")
                password = input("Password: ")
                user = clinic.login(email, password)
                if user["role"] == "doctor":
                    doctor_menu(clinic, user)
                elif user["role"] == "patient":
                    patient_menu(clinic, user)
                else:
                    receptionist_menu(clinic, user)
            elif choice == "0":
                print("Goodbye.")
                return
            else:
                print("Invalid menu option.")
        except ClinicError as error:
            print("Error:", error)


if __name__ == "__main__":
    main()
