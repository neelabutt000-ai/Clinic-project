import csv
import hmac
import io
import os
import secrets
from datetime import date, datetime
from functools import wraps

from flask import (
    Flask,
    Response,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from main import Clinic, ClinicError, WEEKDAYS


HERO_PHOTO_URL = (
    "https://images.unsplash.com/photo-1559839734-2b71ea197ec2"
    "?auto=format&fit=crop&w=1000&q=85"
)

DEMO_DOCTORS = [
    {
        "name": "Dr. Ayesha Shah",
        "specialty": "Family Medicine",
        "bio": "Sample profile focused on preventive care and family health.",
        "qualifications": "MBBS, MCPS (Family Medicine)",
        "years_experience": 8,
        "conditions_treated": "High blood pressure, type 2 diabetes, seasonal infections, asthma, preventive health",
        "consultation_fee_pkr": 2500,
        "photo_url": "https://images.unsplash.com/photo-1559839734-2b71ea197ec2?auto=format&fit=crop&w=800&q=85",
        "weekdays": (0, 1, 2, 3, 4),
        "hours": ("09:00", "17:00"),
        "break": ("13:00", "14:00"),
    },
    {
        "name": "Dr. Ahmed Khan",
        "specialty": "Cardiology",
        "bio": "Heart health consultations covering prevention, symptoms, and follow-up care.",
        "qualifications": "MBBS, FCPS (Cardiology)",
        "years_experience": 12,
        "conditions_treated": "Hypertension, chest discomfort, arrhythmia, heart disease prevention",
        "consultation_fee_pkr": 3500,
        "photo_url": "/static/doctors/male-doctor-1.jpg",
        "weekdays": (0, 1, 2, 3, 4),
        "hours": ("09:30", "17:30"),
        "break": ("13:30", "14:00"),
    },
    {
        "name": "Dr. Sara Malik",
        "specialty": "Dermatology",
        "bio": "Skin, hair, and nail care with a focus on practical long-term treatment plans.",
        "qualifications": "MBBS, FCPS (Dermatology)",
        "years_experience": 9,
        "conditions_treated": "Acne, eczema, psoriasis, hair loss, skin allergies",
        "consultation_fee_pkr": 3000,
        "photo_url": "/static/doctors/female-doctor.jpg",
        "weekdays": (0, 2, 3, 5),
        "hours": ("10:00", "18:00"),
        "break": ("14:00", "14:30"),
    },
    {
        "name": "Dr. Omar Farooq",
        "specialty": "Orthopedics",
        "bio": "Musculoskeletal and joint care for injury recovery and mobility concerns.",
        "qualifications": "MBBS, FCPS (Orthopedics)",
        "years_experience": 14,
        "conditions_treated": "Joint pain, sports injuries, back pain, fractures, arthritis",
        "consultation_fee_pkr": 4000,
        "photo_url": "/static/doctors/male-doctor-2.jpg",
        "weekdays": (1, 2, 3, 4, 5),
        "hours": ("08:30", "16:30"),
        "break": ("12:30", "13:00"),
    },
    {
        "name": "Dr. Hira Iqbal",
        "specialty": "Pediatrics",
        "bio": "Family-centered care for infants, children, and adolescents.",
        "qualifications": "MBBS, FCPS (Pediatrics)",
        "years_experience": 10,
        "conditions_treated": "Child wellness, vaccinations, infections, growth and nutrition",
        "consultation_fee_pkr": 2800,
        "photo_url": "/static/doctors/female-doctor.jpg",
        "weekdays": (0, 1, 3, 4, 5),
        "hours": ("09:00", "15:00"),
        "break": ("12:00", "12:30"),
    },
    {
        "name": "Dr. Bilal Hussain",
        "specialty": "Neurology",
        "bio": "Consultations for headaches, nerve conditions, and neurological symptoms.",
        "qualifications": "MBBS, FCPS (Neurology)",
        "years_experience": 11,
        "conditions_treated": "Migraines, neuropathy, epilepsy, dizziness, neurological follow-up",
        "consultation_fee_pkr": 3800,
        "photo_url": "/static/doctors/male-doctor-1.jpg",
        "weekdays": (0, 2, 4),
        "hours": ("11:00", "19:00"),
        "break": ("15:00", "15:30"),
    },
]

HOME_DEMO_PORTRAITS = (
    "/static/doctors/female-doctor.jpg",
    "/static/doctors/male-doctor-1.jpg",
    "/static/doctors/male-doctor-2.jpg",
)

HOME_FEMALE_NAMES = {
    "ayesha", "sara", "sana", "hira", "amina", "maryam", "fatima",
}

HOME_SPECIALTY_GROUPS = (
    {
        "name": "General Checkup",
        "aliases": (
            "general checkup", "general physician", "general practitioner",
            "general practice", "general medicine", "family medicine",
            "primary care",
        ),
        "sample_specialty": "General Checkup",
        "qualifications": "MBBS, MCPS (Family Medicine)",
        "care_areas": "Preventive health, routine checkups, and common health concerns",
        "consultation_fee_pkr": 2500,
        "profiles": (
            ("Dr. Ayesha Shah", 8),
            ("Dr. Ahmed Khan", 7),
        ),
    },
)

def _home_specialty_for(specialty):
    normalized = (specialty or "").casefold()
    return next(
        (
            group
            for group in HOME_SPECIALTY_GROUPS
            if any(alias in normalized for alias in group["aliases"])
        ),
        None,
    )


def _home_demo_profile(name, experience, group, existing_profiles, portrait_url):
    profile = dict(existing_profiles.get(name, {}))
    if not profile:
        profile = {
            "name": name,
            "specialty": group["sample_specialty"],
            "bio": f"Illustrative profile for {group['name'].lower()} visits.",
            "qualifications": group["qualifications"],
            "years_experience": experience,
            "conditions_treated": group["care_areas"],
            "consultation_fee_pkr": group["consultation_fee_pkr"],
            "weekdays": (0, 1, 2, 3, 4),
            "hours": ("09:00", "17:00"),
            "break": ("13:00", "14:00"),
        }
    profile["photo_url"] = portrait_url
    profile["is_demo"] = True
    profile["weekly_hours"] = {
        weekday: profile["hours"] for weekday in profile["weekdays"]
    }
    profile["weekly_breaks"] = {
        weekday: [profile["break"]] for weekday in profile["weekdays"]
    }
    return profile


def _next_home_portrait(name, used_photo_urls, preferred_index):
    first_name = name.replace("Dr.", "").strip().split()[0].casefold()
    candidates = (
        ("/static/doctors/female-doctor.jpg",)
        if first_name in HOME_FEMALE_NAMES
        else (
            "/static/doctors/male-doctor-1.jpg",
            "/static/doctors/male-doctor-2.jpg",
        )
    )
    for offset in range(len(candidates)):
        portrait_url = candidates[(preferred_index + offset) % len(candidates)]
        if portrait_url not in used_photo_urls:
            used_photo_urls.add(portrait_url)
            return portrait_url
    portrait_url = candidates[preferred_index % len(candidates)]
    used_photo_urls.add(portrait_url)
    return portrait_url


def _home_doctor_with_schedule(doctor, clinic_instance):
    provider = dict(doctor)
    weekly_hours, weekly_breaks = clinic_instance.get_schedule(provider["user_id"])
    provider["weekly_hours"] = {
        item["weekday"]: (item["start_time"], item["end_time"])
        for item in weekly_hours
    }
    provider["weekly_breaks"] = {}
    for item in weekly_breaks:
        provider["weekly_breaks"].setdefault(item["weekday"], []).append(
            (item["start_time"], item["end_time"])
        )
    return provider


def seed_demo_data(clinic_instance):
    with clinic_instance.connection() as connection:
        existing_doctors = {
            row["email"]: row["user_id"]
            for row in connection.execute(
                """
                SELECT user_id, email FROM users
                WHERE role = 'doctor' AND email LIKE 'demo-doc-%@example.invalid'
                """
            )
        }
        existing_receptionists = {
            row["email"]
            for row in connection.execute(
                """
                SELECT email FROM users
                WHERE role = 'receptionist' AND email LIKE 'demo-receptionist-%@example.invalid'
                """
            )
        }
        existing_patients = {
            row["email"]
            for row in connection.execute(
                """
                SELECT email FROM users
                WHERE role = 'patient' AND email LIKE 'demo-patient-%@example.invalid'
                """
            )
        }
        existing_names = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM users WHERE role IN ('doctor', 'patient')"
            )
        }

    for index, profile in enumerate(DEMO_DOCTORS, start=1):
        email = f"demo-doc-{index}@example.invalid"
        doctor_id = existing_doctors.get(email)
        if doctor_id is None:
            name = profile["name"]
            with clinic_instance.connection() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO users (name, email, password_hash, role)
                    VALUES (?, ?, 'demo-account-disabled', 'doctor')
                    """,
                    (name, email),
                )
                doctor_id = cursor.lastrowid
                connection.execute(
                    """
                    INSERT INTO doctor_profiles
                        (doctor_id, specialty, bio, consultation_fee_pkr, photo_url)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        doctor_id,
                        profile["specialty"],
                        profile["bio"],
                        profile["consultation_fee_pkr"],
                        profile["photo_url"],
                    ),
                )
        else:
            with clinic_instance.connection() as connection:
                connection.execute(
                    "UPDATE users SET name = ?, is_blocked = 0 WHERE user_id = ?",
                    (profile["name"], doctor_id),
                )
        clinic_instance.update_doctor_profile(
            doctor_id,
            profile["specialty"],
            profile["bio"],
            profile["consultation_fee_pkr"],
            profile["photo_url"],
            profile["qualifications"],
            profile["years_experience"],
            profile["conditions_treated"],
        )
        current_hours, _ = clinic_instance.get_schedule(doctor_id)
        if not current_hours:
            for weekday in profile["weekdays"]:
                clinic_instance.set_working_hours(
                    doctor_id, weekday, *profile["hours"]
                )
            for weekday in profile["weekdays"]:
                clinic_instance.add_break(
                    doctor_id, weekday, *profile["break"]
                )

    receptionist_email = "demo-receptionist-1@example.invalid"
    if receptionist_email not in existing_receptionists:
        with clinic_instance.connection() as connection:
            connection.execute(
                """
                INSERT INTO users (name, email, password_hash, role)
                VALUES (?, ?, 'demo-account-disabled', 'receptionist')
                """,
                ("Demo Reception Desk", receptionist_email),
            )

    for index in range(1, 6):
        email = f"demo-patient-{index}@example.invalid"
        if email not in existing_patients:
            with clinic_instance.connection() as connection:
                connection.execute(
                    """
                    INSERT INTO users (name, email, password_hash, role)
                    VALUES (?, ?, 'demo-account-disabled', 'patient')
                    """,
                    (f"Demo Patient {index}", email),
                )


def seed_clinic_profiles(clinic_instance):
    with clinic_instance.connection() as connection:
        existing = {
            row["email"]: row["user_id"]
            for row in connection.execute(
                """
                SELECT user_id, email FROM users
                WHERE role = 'doctor' AND email LIKE 'clinic-doc-%@carepoint.local'
                """
            )
        }

    for index, profile in enumerate(DEMO_DOCTORS, start=1):
        email = f"clinic-doc-{index}@carepoint.local"
        doctor_id = existing.get(email)
        if doctor_id is None:
            with clinic_instance.connection() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO users (name, email, password_hash, role)
                    VALUES (?, ?, 'clinic-account-disabled', 'doctor')
                    """,
                    (profile["name"], email),
                )
                doctor_id = cursor.lastrowid
                connection.execute(
                    """
                    INSERT INTO doctor_profiles
                        (doctor_id, specialty, bio, consultation_fee_pkr, photo_url, is_listed)
                    VALUES (?, ?, ?, ?, ?, 1)
                    """,
                    (
                        doctor_id,
                        profile["specialty"],
                        profile["bio"],
                        profile["consultation_fee_pkr"],
                        profile["photo_url"],
                    ),
                )
        clinic_instance.update_doctor_profile(
            doctor_id,
            profile["specialty"],
            profile["bio"],
            profile["consultation_fee_pkr"],
            profile["photo_url"],
            profile["qualifications"],
            profile["years_experience"],
            profile["conditions_treated"],
        )
        with clinic_instance.connection() as connection:
            connection.execute(
                "UPDATE users SET name = ?, is_blocked = 0 WHERE user_id = ?",
                (profile["name"], doctor_id),
            )
        current_hours, _ = clinic_instance.get_schedule(doctor_id)
        if not current_hours:
            for weekday in profile["weekdays"]:
                clinic_instance.set_working_hours(
                    doctor_id, weekday, *profile["hours"]
                )
            for weekday in profile["weekdays"]:
                clinic_instance.add_break(
                    doctor_id, weekday, *profile["break"]
                )


def archive_legacy_demo_data(clinic_instance):
    with clinic_instance.connection() as connection:
        connection.execute(
            """
            UPDATE users SET is_blocked = 1
            WHERE email LIKE 'demo-doc-%@example.invalid'
               OR email LIKE 'demo-receptionist-%@example.invalid'
            """
        )
        connection.execute(
            """
            UPDATE doctor_profiles SET is_listed = 0
            WHERE doctor_id IN (
                SELECT user_id FROM users
                WHERE email LIKE 'demo-doc-%@example.invalid'
            )
            """
        )


def create_app(database_path=None):
    app = Flask(__name__)
    demo_mode = os.environ.get("CLINIC_DEMO_MODE", "0") == "1"
    if database_path:
        clinic_instance = Clinic(database_path)
    elif demo_mode:
        demo_database_path = os.environ.get("CLINIC_DEMO_DATABASE_PATH") or os.path.join(
            os.path.dirname(__file__), "clinic_demo.db"
        )
        clinic_instance = Clinic(demo_database_path)
    else:
        clinic_instance = Clinic()
    if demo_mode:
        seed_demo_data(clinic_instance)
    else:
        archive_legacy_demo_data(clinic_instance)
        if database_path is None:
            seed_clinic_profiles(clinic_instance)
    app.config.update(
        SECRET_KEY=os.environ.get("CLINIC_SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("CLINIC_HTTPS") == "1",
        ADMIN_SETUP_TOKEN=os.environ.get("CLINIC_ADMIN_SETUP_TOKEN", ""),
        DEMO_MODE=demo_mode,
        CLINIC=clinic_instance,
    )

    def clinic():
        return current_app.config["CLINIC"]

    def current_user():
        saved_user = session.get("user")
        if saved_user is None:
            return None
        try:
            user = clinic().get_session_user(saved_user["user_id"])
        except ClinicError:
            session.clear()
            flash("Your account is no longer available. Contact your clinic.", "error")
            return None
        session["user"] = {
            "user_id": user["user_id"],
            "name": user["name"],
            "role": user["role"],
        }
        user["is_admin"] = clinic().is_admin(user["user_id"])
        g.user = user
        return user

    def require_role(*roles):
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                user = current_user()
                if user is None:
                    return redirect(url_for("login_page"))
                if user["role"] not in roles and not (
                    "admin" in roles and user.get("is_admin")
                ):
                    abort(403)
                return view(*args, **kwargs)

            return wrapped

        return decorator

    @app.before_request
    def protect_forms():
        if request.method == "POST":
            submitted_token = request.form.get("csrf_token", "")
            expected_token = session.get("csrf_token", "")
            if not expected_token or not hmac.compare_digest(
                submitted_token, expected_token
            ):
                abort(400, description="The form expired. Reload the page and try again.")

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self' https://images.unsplash.com; "
            "form-action 'self'; "
            "frame-ancestors 'none'; base-uri 'self'"
        )
        return response

    @app.context_processor
    def inject_template_values():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        def new_transaction_key():
            return secrets.token_urlsafe(24)

        return {
            "csrf_token": session["csrf_token"],
            "user": current_user(),
            "transaction_key": new_transaction_key,
            "demo_mode": current_app.config["DEMO_MODE"],
        }

    @app.get("/")
    def index():
        clinic_instance = clinic()
        active_doctors = [
            doctor
            for doctor in clinic_instance.list_doctors(
                include_demo=current_app.config["DEMO_MODE"]
            )
            if not doctor["is_blocked"]
        ]
        grouped_doctors = {
            group["name"]: [] for group in HOME_SPECIALTY_GROUPS
        }
        other_doctors = []
        for doctor in active_doctors:
            group = _home_specialty_for(doctor["specialty"])
            if group:
                grouped_doctors[group["name"]].append(doctor)
            else:
                other_doctors.append(doctor)

        existing_profiles = {profile["name"]: profile for profile in DEMO_DOCTORS}
        specialty_groups = []
        for group_index, group in enumerate(HOME_SPECIALTY_GROUPS):
            doctors = []
            used_names = set()
            used_photo_urls = set()
            for profile_index, doctor in enumerate(
                grouped_doctors[group["name"]][:2]
            ):
                name = doctor["name"].casefold()
                if name in used_names:
                    continue
                provider = _home_doctor_with_schedule(doctor, clinic_instance)
                if provider.get("is_demo"):
                    provider["photo_url"] = _next_home_portrait(
                        provider["name"],
                        used_photo_urls,
                        group_index + profile_index,
                    )
                if provider.get("photo_url"):
                    used_photo_urls.add(provider["photo_url"])
                doctors.append(provider)
                used_names.add(name)
            for profile_index, (name, experience) in enumerate(group["profiles"]):
                if len(doctors) >= 2:
                    break
                if name.casefold() in used_names:
                    continue
                portrait_url = _next_home_portrait(
                    name,
                    used_photo_urls,
                    group_index + profile_index,
                )
                doctors.append(
                    _home_demo_profile(
                        name,
                        experience,
                        group,
                        existing_profiles,
                        portrait_url,
                    )
                )
                used_names.add(name.casefold())
            specialty_groups.append({"name": group["name"], "doctors": doctors})

        specialties = {
            doctor["specialty"]
            for doctor in active_doctors
            if doctor["specialty"]
        }
        return render_template(
            "home.html",
            specialty_groups=specialty_groups,
            home_demo_portraits=HOME_DEMO_PORTRAITS,
            weekdays=WEEKDAYS,
            registered_doctor_count=len(active_doctors),
            specialty_count=len(specialties),
            hero_photo=HERO_PHOTO_URL,
        )

    @app.get("/login")
    def login_page():
        if current_user():
            return redirect(url_for("dashboard"))
        return render_template("auth.html", mode="login")

    @app.get("/register")
    def register_page():
        if current_user():
            return redirect(url_for("dashboard"))
        return render_template("auth.html", mode="register", today=date.today().isoformat())

    @app.post("/contact")
    def contact_message():
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        service = request.form.get("service", "").strip()
        message = request.form.get("message", "").strip()
        if len(name) < 2 or "@" not in email or not service or len(message) < 10:
            flash("Please complete all contact fields correctly.", "error")
            return redirect(url_for("index") + "#contact")
        with clinic().connection() as connection:
            connection.execute(
                """
                INSERT INTO contact_messages (name, email, service, message, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    name,
                    email,
                    service,
                    message,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
        flash("Your message has been saved for the clinic.", "success")
        return redirect(url_for("index") + "#contact")

    @app.get("/setup-admin")
    def setup_admin_page():
        if len(current_app.config["ADMIN_SETUP_TOKEN"]) < 32 or clinic().admin_exists():
            abort(404)
        if current_user():
            return redirect(url_for("dashboard"))
        return render_template("admin_setup.html")

    @app.post("/setup-admin")
    def setup_admin():
        if len(current_app.config["ADMIN_SETUP_TOKEN"]) < 32 or clinic().admin_exists():
            abort(404)
        try:
            clinic().create_admin(
                request.form.get("name", ""),
                request.form.get("email", ""),
                request.form.get("password", ""),
                request.form.get("setup_token", ""),
                current_app.config["ADMIN_SETUP_TOKEN"],
            )
        except ClinicError as error:
            flash(str(error), "error")
            return render_template(
                "admin_setup.html",
                form_name=request.form.get("name", ""),
                form_email=request.form.get("email", ""),
            ), 400
        flash("Administrator account created. Sign in with your new credentials.", "success")
        return redirect(url_for("login_page"))

    @app.get("/doctors")
    def doctor_directory():
        selected_day = request.args.get("date", date.today().isoformat())
        duration_value = request.args.get("duration", "30")
        search_query = request.args.get("q", "").strip()
        specialty_filter = request.args.get("specialty", "").strip()
        directory_error = None
        try:
            selected_date = date.fromisoformat(selected_day)
            duration = int(duration_value)
            if selected_date < date.today():
                raise ClinicError("Choose today or a future date.")
            if duration <= 0:
                raise ClinicError("Duration must be a positive number of minutes.")
        except (ClinicError, TypeError, ValueError) as error:
            directory_error = str(error) or "Enter a valid date and duration."
            selected_day = date.today().isoformat()
            duration_value = "30"
            duration = 30

        registered_doctors = []
        for doctor in clinic().list_doctors(
            include_demo=current_app.config["DEMO_MODE"]
        ):
            searchable = " ".join(
                (
                    doctor["name"] or "",
                    doctor["specialty"] or "",
                    doctor["qualifications"] or "",
                    doctor["conditions_treated"] or "",
                )
            ).casefold()
            if search_query and search_query.casefold() not in searchable:
                continue
            if specialty_filter and specialty_filter.casefold() not in (
                doctor["specialty"] or ""
            ).casefold():
                continue
            weekly_hours, _ = clinic().get_schedule(doctor["user_id"])
            try:
                day_availability = clinic().get_day_availability(
                    doctor["user_id"], selected_day, duration
                )
            except ClinicError as error:
                day_availability = {
                    "working_hours": None,
                    "breaks": [],
                    "available": [],
                    "reason": str(error),
                }
            registered_doctors.append(
                {
                    **dict(doctor),
                    "weekly_hours": {
                        item["weekday"]: (item["start_time"], item["end_time"])
                        for item in weekly_hours
                    },
                    "day_availability": day_availability,
                }
            )
        return render_template(
            "doctors.html",
            registered_doctors=registered_doctors,
            weekdays=WEEKDAYS,
            selected_day=selected_day,
            selected_duration=duration_value,
            search_query=search_query,
            selected_specialty=specialty_filter,
            specialties=sorted({
                doctor["specialty"]
                for doctor in clinic().list_doctors(
                    include_demo=current_app.config["DEMO_MODE"]
                )
                if doctor["specialty"]
            }),
            selected_weekday=selected_date.weekday(),
            hero_photo=HERO_PHOTO_URL,
            directory_error=directory_error,
            today=date.today().isoformat(),
        )

    @app.post("/register")
    def register():
        if current_user():
            abort(403)
        role = request.form.get("role", "")
        try:
            clinic().register(
                role,
                request.form.get("name", ""),
                request.form.get("email", ""),
                request.form.get("password", ""),
                {
                    "phone": request.form.get("phone", ""),
                    "date_of_birth": "",
                    "emergency_contact_name": "",
                    "emergency_contact_phone": "",
                }
                if role == "patient"
                else None,
            )
        except ClinicError as error:
            flash(str(error), "error")
            return render_template(
                "auth.html",
                mode="register",
                form_name=request.form.get("name", ""),
                form_email=request.form.get("email", ""),
                form_role=role,
                form_phone=request.form.get("phone", ""),
                today=date.today().isoformat(),
            ), 400
        flash("Your account has been created. You can now sign in.", "success")
        return redirect(url_for("login_page"))

    @app.post("/login")
    def login():
        try:
            account = clinic().login(
                request.form.get("email", ""),
                request.form.get("password", ""),
            )
        except ClinicError as error:
            flash(str(error), "error")
            return render_template(
                "auth.html", mode="login", form_email=request.form.get("email", "")
            ), 401
        session.clear()
        session["user"] = {
            "user_id": account["user_id"],
            "name": account["name"],
            "role": account["role"],
        }
        session["csrf_token"] = secrets.token_urlsafe(32)
        return redirect(url_for("dashboard"))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.get("/dashboard")
    @require_role("patient", "doctor", "receptionist")
    def dashboard():
        account = current_user()
        bookable_doctors = clinic().list_doctors(
            include_demo=current_app.config["DEMO_MODE"]
        )
        doctors = bookable_doctors
        all_doctors = clinic().list_doctors(
            include_unlisted=True,
            include_demo=current_app.config["DEMO_MODE"],
        )
        patients = []
        receptionists = []
        appointments = []
        schedule = []
        breaks = []
        doctor_profile = None
        selected_day = request.args.get("date", date.today().isoformat())
        try:
            selected_day = date.fromisoformat(selected_day).isoformat()
        except (TypeError, ValueError):
            flash("The selected appointment date was invalid; showing today instead.", "error")
            selected_day = date.today().isoformat()
        availability = []
        availability_error = None
        upcoming_appointments = []
        clinical_records = []
        clinical_appointments = []
        queue_entries = []
        queueable_appointments = []
        operations_summary = None

        if account["role"] == "patient":
            appointments = clinic().appointments_for_patient(account["user_id"])
            upcoming_appointments = clinic().upcoming_appointments_for_patient(
                account["user_id"]
            )
            clinical_records = clinic().clinical_records_for_user(
                account["user_id"], "patient"
            )
            doctor_id = request.args.get("doctor_id", "")
            duration = request.args.get("duration", "30")
            if doctor_id:
                try:
                    availability = clinic().available_intervals(
                        int(doctor_id), selected_day, int(duration)
                    )
                except (ClinicError, ValueError) as error:
                    availability_error = str(error) or "Enter a valid doctor and duration."
        elif account["role"] == "doctor":
            schedule, breaks = clinic().get_schedule(account["user_id"])
            clinical_appointments = clinic().clinical_appointments_for_doctor(
                account["user_id"]
            )
            clinical_records = clinic().clinical_records_for_user(
                account["user_id"], "doctor"
            )
            doctor_profile = next(
                (
                    doctor
                    for doctor in all_doctors
                    if doctor["user_id"] == account["user_id"]
                ),
                None,
            )
            try:
                appointments = clinic().appointments_for_doctor(
                    account["user_id"], selected_day
                )
            except ClinicError as error:
                flash(str(error), "error")
                appointments = []
            receptionists = clinic().list_receptionists()
        else:
            doctors = all_doctors
            patients = clinic().list_patients(
                include_demo=current_app.config["DEMO_MODE"]
            )
            if account.get("is_admin"):
                receptionists = clinic().list_receptionists()
            try:
                appointments = clinic().appointments_for_receptionist(selected_day)
            except ClinicError as error:
                flash(str(error), "error")
                appointments = clinic().appointments_for_receptionist()

        patient_profile = None
        finance_summary = None
        finance_appointments = []
        finance_error = None
        finance_date = request.args.get("finance_date", date.today().isoformat())
        finance_period = request.args.get("period", "day")
        if account["role"] == "patient":
            patient_profile = clinic().get_patient_profile(account["user_id"])
        elif account["role"] == "receptionist":
            try:
                finance_summary = clinic().financial_summary(
                    finance_date, finance_period
                )
            except ClinicError as error:
                finance_error = str(error)
                finance_date = date.today().isoformat()
                finance_period = "day"
                finance_summary = clinic().financial_summary(finance_date, finance_period)
            finance_appointments = clinic().appointments_for_finance()
            queue_entries = clinic().queue_entries_for_date(selected_day)
            if selected_day == date.today().isoformat():
                queueable_appointments = clinic().appointments_not_checked_in(selected_day)
            if account.get("is_admin"):
                operations_summary = clinic().operational_summary(finance_date)

        return render_template(
            "dashboard.html",
            doctors=doctors,
            bookable_doctors=bookable_doctors,
            patients=patients,
            receptionists=receptionists,
            appointments=appointments,
            schedule=schedule,
            breaks=breaks,
            doctor_profile=doctor_profile,
            weekdays=WEEKDAYS,
            selected_day=selected_day,
            availability=availability,
            availability_error=availability_error,
            patient_profile=patient_profile,
            finance_summary=finance_summary,
            finance_appointments=finance_appointments,
            finance_error=finance_error,
            finance_date=finance_date,
            finance_period=finance_period,
            upcoming_appointments=upcoming_appointments,
            clinical_records=clinical_records,
            clinical_appointments=clinical_appointments,
            queue_entries=queue_entries,
            queueable_appointments=queueable_appointments,
            operations_summary=operations_summary,
            today=date.today().isoformat(),
        )

    @app.post("/doctor/profile")
    @require_role("doctor")
    def update_doctor_profile():
        try:
            clinic().update_doctor_profile(
                current_user()["user_id"],
                request.form.get("specialty", ""),
                request.form.get("bio", ""),
                int(request.form.get("consultation_fee_pkr", "")),
                request.form.get("photo_url", ""),
                request.form.get("qualifications", ""),
                int(request.form.get("years_experience", "")),
                request.form.get("conditions_treated", ""),
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter a valid whole-number consultation fee.", "error")
        else:
            flash("Your public doctor profile has been updated.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/patient/profile")
    @require_role("patient", "receptionist")
    def update_patient_profile():
        account = current_user()
        try:
            patient_id = (
                account["user_id"]
                if account["role"] == "patient"
                else int(request.form.get("patient_id", ""))
            )
            clinic().update_patient_profile(
                patient_id,
                {
                    "phone": request.form.get("phone", ""),
                    "date_of_birth": "",
                    "emergency_contact_name": "",
                    "emergency_contact_phone": "",
                },
                account,
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid patient contact details.", "error")
        else:
            flash("Patient contact details updated.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/finance/payment")
    @require_role("receptionist")
    def record_payment():
        try:
            transaction_id = clinic().record_payment(
                int(request.form.get("appointment_id", "")),
                int(request.form.get("amount_pkr", "")),
                request.form.get("payment_method", ""),
                request.form.get("external_reference", ""),
                request.form.get("note", ""),
                current_user(),
                request.form.get("request_key", ""),
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid payment details.", "error")
        else:
            flash(f"Payment recorded. Receipt #{transaction_id} is available.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/finance/refund")
    @require_role("receptionist")
    def record_refund():
        try:
            transaction_id = clinic().record_refund(
                int(request.form.get("appointment_id", "")),
                int(request.form.get("amount_pkr", "")),
                request.form.get("payment_method", ""),
                request.form.get("external_reference", ""),
                request.form.get("note", ""),
                current_user(),
                request.form.get("request_key", ""),
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid refund details.", "error")
        else:
            flash(f"Refund recorded. Receipt #{transaction_id} is available.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/finance/expense")
    @require_role("receptionist")
    def record_expense():
        try:
            transaction_id = clinic().record_expense(
                int(request.form.get("amount_pkr", "")),
                request.form.get("category", ""),
                request.form.get("payment_method", ""),
                request.form.get("note", ""),
                request.form.get("external_reference", ""),
                current_user(),
                request.form.get("request_key", ""),
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid expense details.", "error")
        else:
            flash(f"Expense recorded as transaction #{transaction_id}.", "success")
        return redirect(url_for("dashboard"))

    @app.get("/finance/export")
    @require_role("receptionist")
    def export_finances():
        report_date = request.args.get("finance_date", date.today().isoformat())
        period = request.args.get("period", "day")
        try:
            summary = clinic().financial_summary(report_date, period)
        except ClinicError as error:
            abort(400, description=str(error))
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(
            [
                "Transaction ID",
                "Created at",
                "Type",
                "Appointment ID",
                "Patient",
                "Doctor",
                "Amount PKR",
                "Method",
                "Category",
                "Reference",
                "Note",
                "Recorded by",
            ]
        )

        def spreadsheet_safe(value):
            if value is None:
                return ""
            text = str(value)
            if text.startswith(("=", "+", "-", "@", "\t", "\r")):
                return "'" + text
            return text

        for item in summary["transactions"]:
            writer.writerow(
                [spreadsheet_safe(value) for value in [
                    item["transaction_id"],
                    item["created_at"],
                    item["transaction_type"],
                    item["appointment_id"] or "",
                    item["patient_name"] or "",
                    item["doctor_name"] or "",
                    item["amount_pkr"],
                    item["payment_method"],
                    item["category"],
                    item["external_reference"],
                    item["note"],
                    item["recorded_by_name"],
                ]]
            )
        filename = f"carepoint-ledger-{summary['report_date']}-{period}.csv"
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/finance/receipt/<int:transaction_id>")
    @require_role("receptionist")
    def financial_receipt(transaction_id):
        try:
            transaction = clinic().financial_transaction(transaction_id)
        except ClinicError:
            abort(404)
        return render_template("receipt.html", transaction=transaction)

    @app.get("/invoice/<int:appointment_id>")
    @require_role("patient", "receptionist")
    def appointment_invoice(appointment_id):
        try:
            invoice = clinic().appointment_invoice(appointment_id, current_user())
        except ClinicError:
            abort(404)
        return render_template("invoice.html", invoice=invoice)

    @app.post("/book")
    @require_role("patient", "receptionist")
    def book():
        account = current_user()
        patient_id = (
            account["user_id"]
            if account["role"] == "patient"
            else request.form.get("patient_id", "")
        )
        try:
            appointment_id = clinic().book(
                int(request.form.get("doctor_id", "")),
                int(patient_id),
                request.form.get("appointment_date", ""),
                request.form.get("start_time", ""),
                int(request.form.get("duration_minutes", "")),
                account["role"],
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid appointment details.", "error")
        else:
            flash(f"Appointment #{appointment_id} booked successfully.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/queue/check-in/<int:appointment_id>")
    @require_role("receptionist")
    def check_in_appointment(appointment_id):
        try:
            token_number = clinic().check_in_appointment(
                appointment_id, current_user()
            )
        except ClinicError as error:
            flash(str(error), "error")
        else:
            flash(f"Patient checked in. Queue token #{token_number}.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/queue/<int:entry_id>/status")
    @require_role("receptionist")
    def update_queue_status(entry_id):
        try:
            clinic().update_queue_status(
                entry_id, request.form.get("status", ""), current_user()
            )
        except ClinicError as error:
            flash(str(error), "error")
        else:
            flash("Queue status updated.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/clinical-record")
    @require_role("doctor")
    def create_clinical_record():
        try:
            record_id = clinic().create_clinical_record(
                current_user()["user_id"],
                int(request.form.get("appointment_id", "")),
                request.form.get("record_type", ""),
                request.form.get("title", ""),
                request.form.get("details", ""),
                request.form.get("follow_up_date", ""),
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid clinical record details.", "error")
        else:
            flash(f"Clinical record #{record_id} saved.", "success")
        return redirect(url_for("dashboard"))

    @app.get("/clinical-record/<int:record_id>")
    @require_role("doctor", "patient")
    def view_clinical_record(record_id):
        try:
            record = clinic().clinical_record(record_id, current_user())
        except ClinicError:
            abort(404)
        return render_template("clinical_record.html", record=record)

    @app.post("/cancel/<int:appointment_id>")
    @require_role("patient", "receptionist")
    def cancel(appointment_id):
        try:
            clinic().cancel(appointment_id, current_user())
        except ClinicError as error:
            flash(str(error), "error")
        else:
            flash("Appointment cancelled. Its record remains in the database.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/reschedule/<int:appointment_id>")
    @require_role("patient", "receptionist")
    def reschedule(appointment_id):
        try:
            clinic().reschedule(
                appointment_id,
                current_user(),
                request.form.get("appointment_date", ""),
                request.form.get("start_time", ""),
                int(request.form.get("duration_minutes", "")),
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid appointment details.", "error")
        else:
            flash("Appointment rescheduled.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/schedule")
    @require_role("doctor")
    def set_schedule():
        try:
            clinic().set_working_hours(
                current_user()["user_id"],
                int(request.form.get("weekday", "")),
                request.form.get("start_time", ""),
                request.form.get("end_time", ""),
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid working hours.", "error")
        else:
            flash("Working hours saved.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/break")
    @require_role("doctor")
    def add_break():
        try:
            clinic().add_break(
                current_user()["user_id"],
                int(request.form.get("weekday", "")),
                request.form.get("start_time", ""),
                request.form.get("end_time", ""),
            )
        except (ClinicError, ValueError) as error:
            flash(str(error) or "Enter valid break details.", "error")
        else:
            flash("Break added.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/day-off")
    @require_role("doctor")
    def add_day_off():
        try:
            clinic().mark_day_off(
                current_user()["user_id"],
                request.form.get("off_date", ""),
                request.form.get("reason", ""),
            )
        except ClinicError as error:
            flash(str(error), "error")
        else:
            flash("Day off saved.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/no-show/<int:appointment_id>")
    @require_role("doctor", "receptionist")
    def mark_no_show(appointment_id):
        try:
            clinic().mark_no_show(appointment_id, current_user())
        except ClinicError as error:
            flash(str(error), "error")
        else:
            flash("Appointment marked as no-show.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/doctor/<int:doctor_id>/block")
    @require_role("receptionist")
    def toggle_doctor(doctor_id):
        doctor = next(
            (
                item
                for item in clinic().list_doctors(
                    include_unlisted=True,
                    include_demo=current_app.config["DEMO_MODE"],
                )
                if item["user_id"] == doctor_id
            ),
            None,
        )
        if doctor is None:
            abort(404)
        try:
            clinic().set_doctor_blocked(doctor_id, not bool(doctor["is_blocked"]))
        except ClinicError as error:
            flash(str(error), "error")
        else:
            state = "blocked" if not doctor["is_blocked"] else "unblocked"
            flash(f"Doctor account {state}.", "success")
        return redirect(url_for("dashboard"))

    @app.post("/receptionist/<int:receptionist_id>/block")
    @require_role("doctor", "admin")
    def toggle_receptionist(receptionist_id):
        receptionist = next(
            (
                item
                for item in clinic().list_receptionists()
                if item["user_id"] == receptionist_id
            ),
            None,
        )
        if receptionist is None:
            abort(404)
        try:
            clinic().set_receptionist_blocked(
                receptionist_id, not bool(receptionist["is_blocked"])
            )
        except ClinicError as error:
            flash(str(error), "error")
        else:
            state = "blocked" if not receptionist["is_blocked"] else "unblocked"
            flash(f"Receptionist account {state}.", "success")
        return redirect(url_for("dashboard"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
