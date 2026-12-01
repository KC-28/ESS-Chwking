import os
import secrets
import sqlite3
import sys
import threading
import time
from datetime import date, datetime, timedelta
from functools import wraps

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
if getattr(sys, "frozen", False):
    # Keep user data outside the installed program so upgrades do not overwrite it.
    DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "SMChowkingTeamDesk")
else:
    DATA_DIR = BASE_DIR
os.makedirs(DATA_DIR, exist_ok=True)
DATABASE = os.path.join(DATA_DIR, "schedule.db")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
BACKUP_RETENTION = 12
_backup_lock = threading.Lock()
app = Flask(__name__)
secret_key_path = os.path.join(DATA_DIR, "secret.key")
if os.environ.get("SECRET_KEY"):
    secret_key = os.environ["SECRET_KEY"]
elif os.path.exists(secret_key_path):
    with open(secret_key_path, "r", encoding="utf-8") as secret_file:
        secret_key = secret_file.read().strip()
else:
    secret_key = secrets.token_hex(32)
    with open(secret_key_path, "w", encoding="utf-8") as secret_file:
        secret_file.write(secret_key)
app.config.update(SECRET_KEY=secret_key, DATABASE=DATABASE)
SHIFTS = {"Morning": ("06:00", "14:00"), "Afternoon": ("14:00", "22:00"), "Closing": ("16:00", "00:00"), "Rest Day": (None, None)}
LABELS = {"Internal": "Kitchen", "External": "Dining", "Morning": "Opening", "Afternoon": "Mid"}
app.add_template_filter(lambda value: LABELS.get(value, value), "label")


def hash_password(password):
    # Python builds without OpenSSL scrypt support can still use PBKDF2.
    return generate_password_hash(password, method="pbkdf2:sha256")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    db = get_db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS admins (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS employees (id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, position TEXT NOT NULL, team_type TEXT NOT NULL DEFAULT 'External', contact TEXT, status TEXT NOT NULL DEFAULT 'Active', username TEXT UNIQUE, password_hash TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS schedules (id INTEGER PRIMARY KEY, employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE, schedule_date TEXT NOT NULL, shift_type TEXT NOT NULL, start_time TEXT, end_time TEXT, notes TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(employee_id,schedule_date));
    CREATE TABLE IF NOT EXISTS dtr_entries (id INTEGER PRIMARY KEY, employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE, work_date TEXT NOT NULL, time_in TEXT, time_out TEXT, notes TEXT, source TEXT NOT NULL DEFAULT 'Physical logbook (transcribed by Admin)', entered_by TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(employee_id,work_date));
    CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY, employee_id INTEGER NOT NULL REFERENCES employees(id) ON DELETE CASCADE, request_type TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Pending', admin_note TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, decided_at TEXT, requested_shift TEXT);
    """)
    cols = {row[1] for row in db.execute("PRAGMA table_info(employees)")}
    needs_team_type_migration = "team_type" not in cols
    for name, typ in (("username", "TEXT"), ("password_hash", "TEXT"), ("team_type", "TEXT NOT NULL DEFAULT 'External'")):
        if name not in cols:
            db.execute(f"ALTER TABLE employees ADD COLUMN {name} {typ}")
    if needs_team_type_migration:
        db.execute("UPDATE employees SET team_type='Internal' WHERE lower(position) LIKE '%kitchen%' OR lower(position) LIKE '%dishwasher%' OR lower(position) LIKE '%cook%'")
    request_cols = {row[1] for row in db.execute("PRAGMA table_info(requests)")}
    if "requested_shift" not in request_cols:
        db.execute("ALTER TABLE requests ADD COLUMN requested_shift TEXT")
    schedule_cols = {row[1] for row in db.execute("PRAGMA table_info(schedules)")}
    for name in ("start_time", "end_time"):
        if name not in schedule_cols:
            db.execute(f"ALTER TABLE schedules ADD COLUMN {name} TEXT")
    db.execute("UPDATE schedules SET start_time=CASE shift_type WHEN 'Morning' THEN '06:00' WHEN 'Afternoon' THEN '14:00' WHEN 'Closing' THEN '16:00' END, end_time=CASE shift_type WHEN 'Morning' THEN '14:00' WHEN 'Afternoon' THEN '22:00' WHEN 'Closing' THEN '00:00' END WHERE start_time IS NULL")
    if not db.execute("SELECT id FROM admins LIMIT 1").fetchone():
        db.execute("INSERT INTO admins (username,password_hash) VALUES (?,?)", ("admin", hash_password("admin123")))
    db.commit()


def create_weekly_backup():
    """Create one consistent SQLite backup per ISO week, retaining the latest 12."""
    now = datetime.now()
    iso_year, iso_week, _ = now.isocalendar()
    os.makedirs(BACKUP_DIR, exist_ok=True)
    destination = os.path.join(BACKUP_DIR, f"schedule-{iso_year}-W{iso_week:02d}.sqlite3")
    if os.path.exists(destination):
        return destination, False

    temporary = destination + ".tmp"
    with _backup_lock:
        if os.path.exists(destination):
            return destination, False
        try:
            source_db = sqlite3.connect(app.config["DATABASE"])
            backup_db = sqlite3.connect(temporary)
            try:
                source_db.backup(backup_db)
            finally:
                backup_db.close()
                source_db.close()
            os.replace(temporary, destination)
        except Exception:
            if os.path.exists(temporary):
                os.remove(temporary)
            raise

        backups = sorted(
            (os.path.join(BACKUP_DIR, name) for name in os.listdir(BACKUP_DIR)
             if name.startswith("schedule-") and name.endswith(".sqlite3")),
            reverse=True,
        )
        for old_backup in backups[BACKUP_RETENTION:]:
            os.remove(old_backup)
    return destination, True


def run_backup_scheduler():
    """Check hourly so the weekly copy is made even when the browser is idle."""
    while True:
        try:
            path, created = create_weekly_backup()
            if created:
                app.logger.info("Created weekly database backup: %s", path)
        except Exception:
            app.logger.exception("Could not create the weekly database backup")
        time.sleep(60 * 60)


def login_required(role=None):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not session.get("user_id"):
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("login"))
            if role and session.get("role") != role:
                flash("You don't have access to that page.", "danger")
                return redirect(url_for("home"))
            return view(*args, **kwargs)
        return wrapped
    return decorate


def clean(value):
    return (value or "").strip()


def valid_date(value):
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except (ValueError, TypeError):
        return False


def week_start(value):
    d = datetime.strptime(value, "%Y-%m-%d").date()
    return d - timedelta(days=d.weekday())


def set_shift_times(shift, start, end):
    if shift == "Rest Day":
        return None, None
    if not start or not end:
        return SHIFTS.get(shift, (None, None))
    datetime.strptime(start, "%H:%M")
    datetime.strptime(end, "%H:%M")
    return start, end


def dtr_hours(time_in, time_out):
    """Elapsed hours between transcribed times; overnight time-outs cross midnight."""
    try:
        start = datetime.strptime(time_in, "%H:%M")
        end = datetime.strptime(time_out, "%H:%M")
    except (TypeError, ValueError):
        return 0.0
    if end < start:
        end += timedelta(days=1)
    return round((end - start).total_seconds() / 3600, 2)


@app.route("/")
@login_required()
def home():
    return redirect(url_for("dashboard" if session["role"] == "admin" else "employee_portal"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("home"))
    if request.method == "POST":
        db = get_db()
        username, password = clean(request.form.get("username")), request.form.get("password", "")
        admin = db.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
        if admin and check_password_hash(admin["password_hash"], password):
            session.clear(); session.update(user_id=admin["id"], role="admin", user_name=admin["username"])
            return redirect(url_for("dashboard"))
        employee = db.execute("SELECT * FROM employees WHERE username=? AND status='Active'", (username,)).fetchone()
        if employee and employee["password_hash"] and check_password_hash(employee["password_hash"], password):
            session.clear(); session.update(user_id=employee["id"], role="employee", user_name=employee["full_name"])
            return redirect(url_for("employee_portal"))
        flash("Invalid username or password.", "danger")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required()
def logout():
    session.clear(); flash("You have been signed out.", "success")
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required("admin")
def dashboard():
    db, today = get_db(), date.today().isoformat()
    counts = {"employees": db.execute("SELECT COUNT(*) FROM employees WHERE status='Active'").fetchone()[0], "today": db.execute("SELECT COUNT(*) FROM schedules WHERE schedule_date=? AND shift_type NOT IN ('Rest Day','Approved Leave')", (today,)).fetchone()[0], "requests": db.execute("SELECT COUNT(*) FROM requests WHERE status='Pending'").fetchone()[0]}
    rows = db.execute("SELECT s.*,e.full_name,e.position FROM schedules s JOIN employees e ON e.id=s.employee_id WHERE schedule_date=? ORDER BY start_time,e.full_name", (today,)).fetchall()
    return render_template("dashboard.html", counts=counts, today=today, schedules=rows, shift_hours=dtr_hours)


@app.route("/employees")
@login_required("admin")
def employees():
    q = clean(request.args.get("q")); db = get_db()
    rows = db.execute("SELECT * FROM employees WHERE full_name LIKE ? OR position LIKE ? OR team_type LIKE ? OR contact LIKE ? ORDER BY full_name", (f"%{q}%",)*4).fetchall()
    return render_template("employees.html", employees=rows, query=q)


@app.route("/employees/add", methods=["GET", "POST"])
@login_required("admin")
def add_employee():
    if request.method == "POST":
        name, position = clean(request.form.get("full_name")), clean(request.form.get("position"))
        username, password = clean(request.form.get("username")), request.form.get("password", "")
        team_type = request.form.get("team_type", "")
        if not name or not position or not username or len(password) < 8 or team_type not in ("Internal", "External"):
            flash("Enter the employee details, choose Dining or Kitchen, and use a password of at least 8 characters.", "danger")
        else:
            try:
                get_db().execute("INSERT INTO employees(full_name,position,team_type,contact,status,username,password_hash) VALUES(?,?,?,?,?,?,?)", (name, position, team_type, clean(request.form.get("contact")), request.form.get("status", "Active"), username, hash_password(password)))
                get_db().commit(); flash("Employee record and sign-in created.", "success"); return redirect(url_for("employees"))
            except sqlite3.IntegrityError:
                flash("That username is already in use.", "danger")
    return render_template("employee_form.html", employee=None)


@app.route("/employees/<int:employee_id>/edit", methods=["GET", "POST"])
@login_required("admin")
def edit_employee(employee_id):
    db = get_db(); employee = db.execute("SELECT * FROM employees WHERE id=?", (employee_id,)).fetchone()
    if not employee: flash("Employee not found.", "danger"); return redirect(url_for("employees"))
    if request.method == "POST":
        try:
            username = clean(request.form.get("username"))
            password = request.form.get("password", "")
            team_type = request.form.get("team_type", "")
            if not clean(request.form.get("full_name")) or not clean(request.form.get("position")): raise ValueError("Enter the employee's full name and position.")
            if not username: raise ValueError("A username is required.")
            if team_type not in ("Internal", "External"): raise ValueError("Choose Dining or Kitchen.")
            if password and len(password) < 8: raise ValueError("A new password must be at least 8 characters.")
            params = [clean(request.form.get("full_name")), clean(request.form.get("position")), team_type, clean(request.form.get("contact")), request.form.get("status", "Active"), username]
            if password:
                db.execute("UPDATE employees SET full_name=?,position=?,team_type=?,contact=?,status=?,username=?,password_hash=? WHERE id=?", (*params, hash_password(password), employee_id))
            else:
                db.execute("UPDATE employees SET full_name=?,position=?,team_type=?,contact=?,status=?,username=? WHERE id=?", (*params, employee_id))
            db.commit(); flash("Employee record updated.", "success"); return redirect(url_for("employees"))
        except ValueError as exc: flash(str(exc), "danger")
        except sqlite3.IntegrityError: flash("That username is already in use.", "danger")
    return render_template("employee_form.html", employee=employee)


@app.route("/employees/<int:employee_id>/delete", methods=["POST"])
@login_required("admin")
def delete_employee(employee_id):
    get_db().execute("DELETE FROM employees WHERE id=?", (employee_id,)); get_db().commit(); flash("Employee record and linked records removed.", "success")
    return redirect(url_for("employees"))


@app.route("/schedules")
@login_required("admin")
def schedules():
    selected = request.args.get("week", date.today().isoformat())
    if not valid_date(selected): selected = date.today().isoformat()
    start = week_start(selected); end = start + timedelta(days=6); db = get_db()
    rows = db.execute("SELECT s.*,e.full_name,e.position,e.team_type FROM schedules s JOIN employees e ON e.id=s.employee_id WHERE schedule_date BETWEEN ? AND ? ORDER BY schedule_date,start_time,e.full_name", (start.isoformat(), end.isoformat())).fetchall()
    employees = db.execute("SELECT id,full_name,position FROM employees WHERE status='Active' ORDER BY full_name").fetchall()
    by_day = { (start + timedelta(days=i)).isoformat(): [] for i in range(7) }
    for row in rows: by_day[row["schedule_date"]].append(row)
    hours = {}
    for row in rows:
        if row["shift_type"] != "Rest Day" and row["start_time"] and row["end_time"]:
            a = datetime.strptime(row["start_time"], "%H:%M"); b = datetime.strptime(row["end_time"], "%H:%M")
            if b <= a: b += timedelta(days=1)
            hours[row["employee_id"]] = hours.get(row["employee_id"], 0) + (b-a).seconds/3600
    return render_template("schedules.html", days=by_day, start=start, end=end, week=start.isoformat(), employees=employees, totals=hours)


@app.route("/schedules/auto-rotate", methods=["POST"])
@login_required("admin")
def auto_rotate_schedule():
    selected = request.form.get("week", date.today().isoformat())
    if not valid_date(selected):
        flash("Choose a valid week before generating the rotation.", "danger")
        return redirect(url_for("schedules"))
    monday = week_start(selected)
    days = [(monday + timedelta(days=offset)).isoformat() for offset in range(7)]
    iso_year, iso_week, _ = monday.isocalendar()
    db = get_db()
    employees = db.execute("SELECT id,full_name FROM employees WHERE status='Active' ORDER BY full_name,id").fetchall()
    if not employees:
        flash("There are no active employees to schedule.", "warning")
        return redirect(url_for("schedules", week=monday.isoformat()))

    shifts = ("Morning", "Afternoon", "Closing")
    inserted = 0
    conflicts = []
    try:
        for employee_index, employee in enumerate(employees):
            existing_rows = db.execute(
                "SELECT schedule_date,shift_type FROM schedules WHERE employee_id=? AND schedule_date BETWEEN ? AND ?",
                (employee["id"], days[0], days[-1]),
            ).fetchall()
            existing = {row["schedule_date"]: row["shift_type"] for row in existing_rows}
            rest_day = next((day for day, shift in existing.items() if shift == "Rest Day"), None)
            if rest_day is None:
                offset = (employee_index + iso_week) % 7
                rest_day = next((days[(offset + step) % 7] for step in range(7)
                                 if days[(offset + step) % 7] not in existing), None)
                if rest_day is None:
                    conflicts.append(employee["full_name"])
                    continue

            for day_index, day in enumerate(days):
                if day in existing:
                    continue
                shift = "Rest Day" if day == rest_day else shifts[(employee_index + day_index + iso_week) % len(shifts)]
                start_time, end_time = SHIFTS[shift]
                db.execute(
                    "INSERT INTO schedules(employee_id,schedule_date,shift_type,start_time,end_time,notes) VALUES(?,?,?,?,?,?)",
                    (employee["id"], day, shift, start_time, end_time, "Auto-rotated"),
                )
                inserted += 1
        db.commit()
    except sqlite3.Error:
        db.rollback()
        app.logger.exception("Could not generate the weekly schedule rotation")
        flash("The weekly rotation could not be saved. The schedule was left unchanged.", "danger")
        return redirect(url_for("schedules", week=monday.isoformat()))

    if inserted:
        flash(f"Rotation added {inserted} schedule entr{'y' if inserted == 1 else 'ies'}; existing shifts were preserved.", "success")
    else:
        flash("No new shifts were needed. Existing entries were preserved.", "info")
    if conflicts:
        flash("A rest day could not be added because these employees already have all seven days assigned without a rest day: " + ", ".join(conflicts), "warning")
    return redirect(url_for("schedules", week=monday.isoformat()))


@app.route("/schedules/save", methods=["POST"])
@login_required("admin")
def save_schedule():
    db = get_db(); day = request.form.get("schedule_date", ""); shift = request.form.get("shift_type", ""); employee_id = request.form.get("employee_id", type=int)
    try:
        if not valid_date(day): raise ValueError("Choose a valid schedule date.")
        if shift not in SHIFTS: raise ValueError("Choose a valid shift.")
        if not db.execute("SELECT id FROM employees WHERE id=? AND status='Active'", (employee_id,)).fetchone(): raise ValueError("Choose an active employee.")
        start, end = set_shift_times(shift, request.form.get("start_time", ""), request.form.get("end_time", ""))
        if start and end:
            a, b = datetime.strptime(start, "%H:%M"), datetime.strptime(end, "%H:%M")
            dur = ((b-a).seconds/3600) if b > a else ((b+timedelta(days=1)-a).seconds/3600)
            if dur <= 0 or dur > 12: raise ValueError("A scheduled shift must be 12 hours or less.")
        db.execute("INSERT INTO schedules(employee_id,schedule_date,shift_type,start_time,end_time,notes) VALUES(?,?,?,?,?,?)", (employee_id, day, shift, start, end, clean(request.form.get("notes"))))
        db.commit(); flash("Shift added to the weekly schedule.", "success")
    except (ValueError, sqlite3.IntegrityError) as exc:
        flash("That employee already has a shift that day." if isinstance(exc, sqlite3.IntegrityError) else str(exc), "danger")
    return redirect(url_for("schedules", week=day if valid_date(day) else date.today().isoformat()))


@app.route("/schedules/<int:schedule_id>/delete", methods=["POST"])
@login_required("admin")
def delete_schedule(schedule_id):
    entry = get_db().execute("SELECT schedule_date FROM schedules WHERE id=?", (schedule_id,)).fetchone()
    get_db().execute("DELETE FROM schedules WHERE id=?", (schedule_id,)); get_db().commit()
    flash("Schedule entry removed.", "success")
    return redirect(url_for("schedules", week=entry["schedule_date"] if entry else date.today().isoformat()))


@app.route("/dtr", methods=["GET", "POST"])
@login_required("admin")
def dtr():
    db = get_db()
    if request.method == "POST":
        employee_id = request.form.get("employee_id", type=int); day = request.form.get("work_date", ""); ti, to = request.form.get("time_in", ""), request.form.get("time_out", "")
        employee = db.execute("SELECT id FROM employees WHERE id=? AND status='Active'", (employee_id,)).fetchone()
        if not employee:
            flash("Choose an active employee.", "danger")
        elif not valid_date(day) or not ti or not to:
            flash("Enter a valid work date, time in, and time out.", "danger")
        else:
            try:
                datetime.strptime(ti, "%H:%M"); datetime.strptime(to, "%H:%M")
                if ti == to: raise ValueError("Time in and time out cannot be the same.")
                db.execute("INSERT INTO dtr_entries(employee_id,work_date,time_in,time_out,notes,entered_by) VALUES(?,?,?,?,?,?)", (employee_id, day, ti, to, clean(request.form.get("notes")), session["user_name"]))
                db.commit(); flash("DTR entry saved as transcribed from the physical logbook.", "success")
            except ValueError: flash("Enter valid time values.", "danger")
            except sqlite3.IntegrityError: flash("A DTR entry already exists for that employee and date. Edit the existing entry to correct it.", "danger")
    selected_employee = request.args.get("employee_id", type=int)
    from_date, to_date = request.args.get("from_date", ""), request.args.get("to_date", "")
    if from_date and not valid_date(from_date): from_date = ""; flash("Invalid start date filter was cleared.", "warning")
    if to_date and not valid_date(to_date): to_date = ""; flash("Invalid end date filter was cleared.", "warning")
    if from_date and to_date and from_date > to_date:
        from_date, to_date = to_date, from_date
        flash("Date range was reordered from earliest to latest.", "info")
    conditions, params = [], []
    if selected_employee:
        conditions.append("d.employee_id=?"); params.append(selected_employee)
    if from_date:
        conditions.append("d.work_date>=?"); params.append(from_date)
    if to_date:
        conditions.append("d.work_date<=?"); params.append(to_date)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    records = [dict(row) for row in db.execute("SELECT d.*,e.full_name FROM dtr_entries d JOIN employees e ON e.id=d.employee_id" + where + " ORDER BY d.work_date DESC,e.full_name", params).fetchall()]
    for row in records: row["hours"] = dtr_hours(row["time_in"], row["time_out"])
    total_hours = round(sum(row["hours"] for row in records), 2)
    employees = db.execute("SELECT id,full_name FROM employees WHERE status='Active' ORDER BY full_name").fetchall()
    all_employees = db.execute("SELECT id,full_name FROM employees ORDER BY full_name").fetchall()
    selected_day = request.args.get("day", date.today().isoformat())
    if not valid_date(selected_day):
        selected_day = date.today().isoformat()
        flash("Invalid attendance date; showing today.", "warning")
    daily_roster = db.execute("""
        SELECT e.id,e.full_name,e.position,e.team_type,s.shift_type,s.start_time,s.end_time,
               d.time_in,d.time_out
        FROM schedules s JOIN employees e ON e.id=s.employee_id
        LEFT JOIN dtr_entries d ON d.employee_id=e.id AND d.work_date=s.schedule_date
        WHERE s.schedule_date=? AND s.shift_type NOT IN ('Rest Day','Approved Leave')
        ORDER BY CASE s.shift_type WHEN 'Morning' THEN 1 WHEN 'Afternoon' THEN 2
             WHEN 'Closing' THEN 3 ELSE 4 END,e.full_name
    """, (selected_day,)).fetchall()
    return render_template("dtr.html", records=records, employees=employees, all_employees=all_employees, today=date.today().isoformat(), selected_employee=selected_employee, from_date=from_date, to_date=to_date, total_hours=total_hours, selected_day=selected_day, daily_roster=daily_roster)


@app.route("/dtr/batch-save", methods=["POST"])
@login_required("admin")
def save_daily_dtr():
    work_date = request.form.get("work_date", "")
    if not valid_date(work_date):
        flash("Choose a valid attendance date.", "danger")
        return redirect(url_for("dtr"))
    db = get_db()
    roster = db.execute("SELECT e.id FROM schedules s JOIN employees e ON e.id=s.employee_id WHERE s.schedule_date=? AND s.shift_type NOT IN ('Rest Day','Approved Leave')", (work_date,)).fetchall()
    if not roster:
        flash("There are no scheduled members to save for that date.", "warning")
        return redirect(url_for("dtr", day=work_date))
    saved = 0
    try:
        for employee in roster:
            employee_id = employee["id"]
            time_in = clean(request.form.get(f"time_in_{employee_id}")) or None
            time_out = clean(request.form.get(f"time_out_{employee_id}")) or None
            for value in (time_in, time_out):
                if value:
                    datetime.strptime(value, "%H:%M")
            if time_in and time_out and time_in == time_out:
                raise ValueError("Time in and time out cannot be the same.")
            if not time_in and not time_out:
                continue  # nothing transcribed for this member; do not create an empty DTR record
            db.execute("""
                INSERT INTO dtr_entries(employee_id,work_date,time_in,time_out,entered_by)
                VALUES(?,?,?,?,?)
                ON CONFLICT(employee_id,work_date) DO UPDATE SET
                    time_in=excluded.time_in,
                    time_out=excluded.time_out,
                    entered_by=excluded.entered_by
            """, (employee_id, work_date, time_in, time_out, session["user_name"]))
            saved += 1
        if not saved:
            flash("Enter a time in or time out for at least one member before saving.", "warning")
            return redirect(url_for("dtr", day=work_date))
        db.commit()
        flash(f"DTR records saved for {saved} scheduled members on {work_date}.", "success")
    except ValueError as exc:
        db.rollback()
        message = str(exc)
        flash(message if message == "Time in and time out cannot be the same." else "Enter valid times using the time fields.", "danger")
    except sqlite3.Error:
        db.rollback()
        app.logger.exception("Could not save the daily DTR batch")
        flash("The DTR batch could not be saved. No records were changed.", "danger")
    return redirect(url_for("dtr", day=work_date, from_date=work_date, to_date=work_date))


@app.route("/dtr/<int:entry_id>/edit", methods=["GET", "POST"])
@login_required("admin")
def edit_dtr(entry_id):
    db = get_db()
    entry = db.execute("SELECT d.*,e.full_name FROM dtr_entries d JOIN employees e ON e.id=d.employee_id WHERE d.id=?", (entry_id,)).fetchone()
    if entry is None:
        flash("DTR entry not found.", "danger")
        return redirect(url_for("dtr"))
    employees = db.execute("SELECT id,full_name FROM employees ORDER BY full_name").fetchall()
    if request.method == "POST":
        employee_id = request.form.get("employee_id", type=int)
        work_date = request.form.get("work_date", "")
        time_in, time_out = request.form.get("time_in", ""), request.form.get("time_out", "")
        if not db.execute("SELECT id FROM employees WHERE id=?", (employee_id,)).fetchone():
            flash("Choose a valid employee.", "danger")
        elif not valid_date(work_date) or not time_in or not time_out:
            flash("Enter a valid work date, time in, and time out.", "danger")
        else:
            try:
                datetime.strptime(time_in, "%H:%M"); datetime.strptime(time_out, "%H:%M")
                if time_in == time_out: raise ValueError("Time in and time out cannot be the same.")
                db.execute("UPDATE dtr_entries SET employee_id=?,work_date=?,time_in=?,time_out=?,notes=? WHERE id=?", (employee_id, work_date, time_in, time_out, clean(request.form.get("notes")), entry_id))
                db.commit()
                flash("DTR correction saved.", "success")
                return redirect(url_for("dtr", employee_id=employee_id, from_date=work_date, to_date=work_date))
            except ValueError as exc: flash(str(exc), "danger")
            except sqlite3.IntegrityError: flash("That employee already has a DTR entry for the selected date.", "danger")
    return render_template("dtr_edit.html", entry=entry, employees=employees)


@app.route("/employees/<int:employee_id>/dtr")
@login_required("admin")
def employee_dtr_report(employee_id):
    db = get_db()
    employee = db.execute("SELECT id,full_name,position,team_type FROM employees WHERE id=?", (employee_id,)).fetchone()
    if employee is None:
        flash("Employee not found.", "danger")
        return redirect(url_for("employees"))
    month = request.args.get("month", date.today().strftime("%Y-%m"))
    try:
        month_start = datetime.strptime(month, "%Y-%m").date().replace(day=1)
    except ValueError:
        month_start = date.today().replace(day=1)
        month = month_start.strftime("%Y-%m")
        flash("Invalid month; showing the current month.", "warning")
    month_end = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    entries = [dict(row) for row in db.execute(
        "SELECT * FROM dtr_entries WHERE employee_id=? AND work_date>=? AND work_date<? ORDER BY work_date",
        (employee_id, month_start.isoformat(), month_end.isoformat()),
    ).fetchall()]
    for row in entries:
        row["hours"] = dtr_hours(row["time_in"], row["time_out"])
        row["complete"] = bool(row["time_in"] and row["time_out"])
    total_hours = round(sum(row["hours"] for row in entries), 2)
    return render_template("dtr_employee.html", employee=employee, entries=entries, total_hours=total_hours, month=month)


@app.route("/requests")
@login_required("admin")
def admin_requests():
    rows = get_db().execute("SELECT r.*,e.full_name FROM requests r JOIN employees e ON e.id=r.employee_id ORDER BY CASE r.status WHEN 'Pending' THEN 0 ELSE 1 END,r.created_at DESC").fetchall()
    return render_template("requests.html", requests=rows, admin=True)


@app.route("/requests/<int:request_id>/decision", methods=["POST"])
@login_required("admin")
def decide_request(request_id):
    status = request.form.get("status")
    if status not in ("Approved", "Declined"): flash("Choose a valid decision.", "danger")
    else:
        db = get_db()
        req = db.execute("SELECT * FROM requests WHERE id=? AND status='Pending'", (request_id,)).fetchone()
        if not req:
            flash("That request was already reviewed or could not be found.", "warning")
            return redirect(url_for("admin_requests"))
        if status == "Approved" and req["request_type"] == "Shift change" and req["requested_shift"] not in ("Morning", "Afternoon", "Closing"):
            flash("This older shift-change request has no requested shift. Ask the employee to submit it again with a proposed shift, or decline it.", "danger")
            return redirect(url_for("admin_requests"))
        try:
            db.execute("BEGIN")
            cursor = db.execute("UPDATE requests SET status=?,admin_note=?,decided_at=CURRENT_TIMESTAMP WHERE id=? AND status='Pending'", (status, clean(request.form.get("admin_note")), request_id))
            if not cursor.rowcount:
                db.rollback()
                flash("That request was already reviewed or could not be found.", "warning")
                return redirect(url_for("admin_requests"))
            if status == "Approved" and req["request_type"] in ("Leave", "Shift change"):
                day = datetime.strptime(req["start_date"], "%Y-%m-%d").date()
                last_day = datetime.strptime(req["end_date"], "%Y-%m-%d").date()
                if req["request_type"] == "Leave":
                    shift, start_time, end_time = "Approved Leave", None, None
                else:
                    shift = req["requested_shift"]
                    start_time, end_time = SHIFTS[shift]
                while day <= last_day:
                    work_date = day.isoformat()
                    note = f"Approved {req['request_type'].lower()} request #{request_id}"
                    db.execute("""
                        INSERT INTO schedules(employee_id,schedule_date,shift_type,start_time,end_time,notes)
                        VALUES(?,?,?,?,?,?)
                        ON CONFLICT(employee_id,schedule_date) DO UPDATE SET
                            shift_type=excluded.shift_type,start_time=excluded.start_time,
                            end_time=excluded.end_time,
                            notes=CASE WHEN schedules.notes IS NULL OR schedules.notes=''
                                THEN excluded.notes ELSE schedules.notes || ' · ' || excluded.notes END,
                            updated_at=CURRENT_TIMESTAMP
                    """, (req["employee_id"], work_date, shift, start_time, end_time, note))
                    day += timedelta(days=1)
            db.commit()
            message = "Request decision saved."
            if status == "Approved" and req["request_type"] == "Leave":
                message = "Leave approved. The employee is removed from the roster and DTR team for the requested dates."
            elif status == "Approved" and req["request_type"] == "Shift change":
                message = f"Shift change approved. The schedule now shows {LABELS.get(req['requested_shift'], req['requested_shift'])} for the requested dates."
            flash(message, "success")
        except (sqlite3.Error, ValueError):
            db.rollback()
            app.logger.exception("Could not apply the approved employee request")
            flash("The request could not be applied. No changes were saved; please review it and try again.", "danger")
    return redirect(url_for("admin_requests"))


@app.route("/my/requests/<int:request_id>/withdraw", methods=["POST"])
@login_required("employee")
def withdraw_request(request_id):
    cursor = get_db().execute(
        "DELETE FROM requests WHERE id=? AND employee_id=? AND status='Pending'",
        (request_id, session["user_id"]),
    )
    get_db().commit()
    if cursor.rowcount:
        flash("Your pending request was withdrawn.", "success")
    else:
        flash("Only your own pending requests can be withdrawn.", "warning")
    return redirect(url_for("employee_portal"))


@app.route("/my", methods=["GET", "POST"])
@login_required("employee")
def employee_portal():
    db = get_db(); employee_id = session["user_id"]
    if request.method == "POST":
        kind, start, end, reason = request.form.get("request_type", ""), request.form.get("start_date", ""), request.form.get("end_date", ""), clean(request.form.get("reason"))
        requested_shift = request.form.get("requested_shift", "") if kind == "Shift change" else None
        if kind not in ("Leave", "Shift change") or not valid_date(start) or not valid_date(end) or end < start or not reason or (kind == "Shift change" and requested_shift not in ("Morning", "Afternoon", "Closing")):
            flash("Complete the request details with valid dates and reason.", "danger")
        else:
            db.execute("INSERT INTO requests(employee_id,request_type,start_date,end_date,reason,requested_shift) VALUES(?,?,?,?,?,?)", (employee_id, kind, start, end, reason, requested_shift)); db.commit(); flash("Request submitted to your Branch Manager / Admin.", "success")
    employee = db.execute("SELECT * FROM employees WHERE id=?", (employee_id,)).fetchone()
    schedules = db.execute("SELECT * FROM schedules WHERE employee_id=? AND schedule_date>=? ORDER BY schedule_date LIMIT 21", (employee_id, date.today().isoformat())).fetchall()
    requests = db.execute("SELECT * FROM requests WHERE employee_id=? ORDER BY created_at DESC", (employee_id,)).fetchall()
    dtr_rows = db.execute("SELECT * FROM dtr_entries WHERE employee_id=? ORDER BY work_date DESC LIMIT 14", (employee_id,)).fetchall()
    return render_template("employee_portal.html", employee=employee, schedules=schedules, requests=requests, dtr_rows=dtr_rows, today=date.today().isoformat())


@app.context_processor
def utility_processor(): return {"current_year": date.today().year, "timedelta": timedelta}


with app.app_context(): init_db()

if __name__ == "__main__":
    threading.Thread(target=run_backup_scheduler, name="weekly-db-backup", daemon=True).start()
    app.run(debug=False)
