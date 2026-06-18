import os
import csv
import sqlite3
from dotenv import load_dotenv
load_dotenv()
from datetime import date, datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, Response
from bus_logic import get_coords, find_nearest_stop, get_sorted_students, BusLogicError
from notifications import (
    init_notification_tables, send_all_notifications,
    handle_sms_reply, demo_cancel_student, undo_cancel_student,
    get_todays_status, get_deadline, minutes_until_deadline,
    is_past_deadline, generate_token
)

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-secret-change-in-production')

# ── Database ──────────────────────────────────────────────────────────────────

def get_db():
    db = sqlite3.connect('smart_bus.db')
    db.row_factory = sqlite3.Row
    return db

def init_db():
    with get_db() as db:
        db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                role TEXT DEFAULT 'driver'
            );
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                address TEXT NOT NULL,
                grade TEXT,
                parent_contact TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                status TEXT NOT NULL,
                nearest_stop TEXT,
                FOREIGN KEY (student_id) REFERENCES students(id)
            );
            CREATE TABLE IF NOT EXISTS coords_cache (
                address TEXT PRIMARY KEY,
                latitude REAL NOT NULL,
                longitude REAL NOT NULL
            );
            INSERT OR IGNORE INTO users (username, password, role)
            VALUES ('admin', 'admin123', 'admin');
        ''')

init_db()
init_notification_tables()

# ── Auth ───────────────────────────────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user' not in session:
            flash('Please log in first.', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get('role') != 'admin':
            flash('Admin access required.', 'error')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated

@app.route('/')
def index():
    return redirect(url_for('dashboard') if 'user' in session else url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        with get_db() as db:
            user = db.execute(
                'SELECT * FROM users WHERE username=? AND password=?', (username, password)
            ).fetchone()
        if user:
            session['user'] = user['username']
            session['role'] = user['role']
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'error')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ── Dashboard ──────────────────────────────────────────────────────────────────

@app.route('/dashboard')
@login_required
def dashboard():
    today = date.today().isoformat()
    with get_db() as db:
        total_students   = db.execute('SELECT COUNT(*) FROM students').fetchone()[0]
        present_today    = db.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='Present'", (today,)).fetchone()[0]
        absent_today     = db.execute("SELECT COUNT(*) FROM attendance WHERE date=? AND status='Absent'",  (today,)).fetchone()[0]
        attendance_taken = db.execute('SELECT COUNT(*) FROM attendance WHERE date=?', (today,)).fetchone()[0] > 0
        recent = db.execute('''
            SELECT s.name, a.status, a.nearest_stop, a.date
            FROM attendance a JOIN students s ON a.student_id = s.id
            ORDER BY a.id DESC LIMIT 10
        ''').fetchall()

    notif_status      = get_todays_status(today)
    riding_count      = sum(1 for s in notif_status if s['status'] == 'riding')
    not_riding_count  = sum(1 for s in notif_status if s['status'] == 'not_riding')
    notifications_sent = any(s['sms_sent'] for s in notif_status)

    return render_template('dashboard.html',
        total_students=total_students,
        present_today=present_today,
        absent_today=absent_today,
        attendance_taken=attendance_taken,
        recent=recent,
        today=today,
        riding_count=riding_count,
        not_riding_count=not_riding_count,
        mins_until_deadline=minutes_until_deadline(today),
        deadline=get_deadline(today),
        notifications_sent=notifications_sent,
        notif_status=notif_status,
        past_deadline=is_past_deadline(today)
    )

# ── Students ───────────────────────────────────────────────────────────────────

@app.route('/students')
@login_required
def students():
    with get_db() as db:
        all_students = db.execute('SELECT * FROM students ORDER BY name').fetchall()
    return render_template('students.html', students=all_students)

@app.route('/add_student', methods=['POST'])
@login_required
def add_student():
    name           = request.form.get('name', '').strip()
    address        = request.form.get('address', '').strip()
    grade          = request.form.get('grade', '').strip()
    parent_contact = request.form.get('parent_contact', '').strip()
    if not name or not address:
        flash('Name and address are required.', 'error')
        return redirect(url_for('students'))
    try:
        lat, lng = get_coords(address)
        if lat == 0.0 and lng == 0.0:
            flash(f'Could not geocode address for {name}.', 'error')
            return redirect(url_for('students'))
        with get_db() as db:
            db.execute('INSERT INTO students (name, address, grade, parent_contact) VALUES (?,?,?,?)',
                       (name, address, grade, parent_contact))
            db.execute('INSERT OR REPLACE INTO coords_cache (address, latitude, longitude) VALUES (?,?,?)',
                       (address, lat, lng))
        flash(f'{name} added.', 'success')
    except Exception as e:
        flash(f'Error: {str(e)}', 'error')
    return redirect(url_for('students'))

@app.route('/edit_student/<int:student_id>', methods=['POST'])
@login_required
def edit_student(student_id):
    data = request.get_json()
    name    = data.get('name', '').strip()
    address = data.get('address', '').strip()
    if not name or not address:
        return jsonify({'error': 'Name and address required'}), 400
    try:
        lat, lng = get_coords(address)
        with get_db() as db:
            db.execute('UPDATE students SET name=?, address=?, grade=?, parent_contact=? WHERE id=?',
                       (name, address, data.get('grade', ''), data.get('parent_contact', ''), student_id))
            db.execute('INSERT OR REPLACE INTO coords_cache (address, latitude, longitude) VALUES (?,?,?)',
                       (address, lat, lng))
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/delete_student/<int:student_id>', methods=['POST'])
@login_required
@admin_required
def delete_student(student_id):
    with get_db() as db:
        db.execute('DELETE FROM students WHERE id=?', (student_id,))
        db.execute('DELETE FROM attendance WHERE student_id=?', (student_id,))
    flash('Student removed.', 'success')
    return redirect(url_for('students'))

# ── Notifications ──────────────────────────────────────────────────────────────

@app.route('/notifications')
@login_required
def notifications():
    today = date.today().isoformat()
    with get_db() as db:
        schedule = db.execute('SELECT departure_time FROM bus_schedule WHERE date=?', (today,)).fetchone()
    return render_template('notifications.html',
        today=today,
        status_list=get_todays_status(today),
        deadline=get_deadline(today),
        mins_until_deadline=minutes_until_deadline(today),
        past_deadline=is_past_deadline(today),
        departure_time=schedule['departure_time'] if schedule else None
    )

@app.route('/notifications/set_time', methods=['POST'])
@login_required
def set_departure_time():
    today    = date.today().isoformat()
    dep_time = request.form.get('departure_time', '').strip()
    if not dep_time:
        flash('Please enter a departure time.', 'error')
        return redirect(url_for('notifications'))
    with get_db() as db:
        db.execute('INSERT OR REPLACE INTO bus_schedule (date, departure_time) VALUES (?,?)', (today, dep_time))
    flash(f'Departure set to {dep_time}. Deadline is 45 min before.', 'success')
    return redirect(url_for('notifications'))

@app.route('/notifications/send', methods=['POST'])
@login_required
def send_notifications():
    today   = date.today().isoformat()
    results = send_all_notifications(today)
    if 'error' in results:
        flash(f'Error: {results["error"]}', 'error')
    else:
        flash(f'Sent {len(results["sent"])} · Skipped {len(results["skipped"])} · Failed {len(results["failed"])}', 'success')
    return redirect(url_for('notifications'))

@app.route('/notifications/demo_cancel/<int:student_id>', methods=['POST'])
@login_required
def demo_cancel(student_id):
    today  = date.today().isoformat()
    result = demo_cancel_student(student_id, today)
    flash(f"Simulated: {result['student_name']}'s parent replied NO.", 'success')
    return redirect(url_for('notifications'))

@app.route('/notifications/undo_cancel/<int:student_id>', methods=['POST'])
@login_required
def undo_cancel(student_id):
    undo_cancel_student(student_id, date.today().isoformat())
    flash('Reset to riding.', 'success')
    return redirect(url_for('notifications'))

# ── Twilio webhook — incoming SMS reply ────────────────────────────────────────

@app.route('/sms/reply', methods=['POST'])
def sms_reply():
    """
    Twilio calls this when a parent texts back.
    We read their number + message, update their student, reply via TwiML.
    """
    from_number = request.form.get('From', '')
    body        = request.form.get('Body', '')
    reply_text  = handle_sms_reply(from_number, body)

    # TwiML response — tells Twilio what to text back
    twiml = f'''<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Message>{reply_text}</Message>
</Response>'''
    return Response(twiml, mimetype='text/xml')

# ── Attendance ──────────────────────────────────────────────────────────────────

@app.route('/attendance', methods=['GET', 'POST'])
@login_required
def attendance():
    today = date.today().isoformat()
    with get_db() as db:
        all_students  = db.execute('SELECT * FROM students ORDER BY name').fetchall()
        already_taken = db.execute('SELECT COUNT(*) FROM attendance WHERE date=?', (today,)).fetchone()[0] > 0

    notif_status = {s['id']: s['status'] for s in get_todays_status(today)}

    if request.method == 'POST':
        if already_taken:
            flash('Attendance already recorded for today.', 'error')
            return redirect(url_for('attendance'))
        present_ids = set(request.form.getlist('present'))
        errors = []
        with get_db() as db:
            for student in all_students:
                status = 'Present' if str(student['id']) in present_ids else 'Absent'
                try:
                    lat, lng = get_coords(student['address'])
                    nearest_stop, _ = find_nearest_stop(lat, lng)
                    db.execute(
                        'INSERT INTO attendance (student_id, date, status, nearest_stop) VALUES (?,?,?,?)',
                        (student['id'], today, status, nearest_stop)
                    )
                except BusLogicError as e:
                    errors.append(f"{student['name']}: {e}")
        flash('Attendance recorded!' if not errors else 'Saved with errors: ' + '; '.join(errors),
              'success' if not errors else 'error')
        return redirect(url_for('dashboard'))

    return render_template('attendance.html',
        students=all_students, today=today,
        already_taken=already_taken, notif_status=notif_status)

@app.route('/attendance/history')
@login_required
def attendance_history():
    with get_db() as db:
        records = db.execute('''
            SELECT s.name, s.grade, a.date, a.status, a.nearest_stop
            FROM attendance a JOIN students s ON a.student_id = s.id
            ORDER BY a.date DESC, s.name
        ''').fetchall()
        dates = db.execute('SELECT DISTINCT date FROM attendance ORDER BY date DESC').fetchall()
    return render_template('attendance_history.html', records=records, dates=[r['date'] for r in dates])

@app.route('/attendance/export')
@login_required
def export_attendance():
    import io
    with get_db() as db:
        records = db.execute('''
            SELECT s.name, s.grade, s.parent_contact, a.date, a.status, a.nearest_stop
            FROM attendance a JOIN students s ON a.student_id = s.id
            ORDER BY a.date DESC, s.name
        ''').fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Name', 'Grade', 'Parent Contact', 'Date', 'Status', 'Nearest Stop'])
    for r in records:
        writer.writerow([r['name'], r['grade'], r['parent_contact'], r['date'], r['status'], r['nearest_stop']])
    return Response(output.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename=attendance_export.csv'})

# ── Bus Route ──────────────────────────────────────────────────────────────────

@app.route('/bus_route')
@login_required
def bus_route():
    return render_template('map.html', ors_key=os.environ.get('ORS_API_KEY', ''))

@app.route('/api/bus_route')
@login_required
def api_bus_route():
    today = date.today().isoformat()
    try:
        with get_db() as db:
            present = db.execute('''
                SELECT s.name, s.address, a.nearest_stop
                FROM attendance a JOIN students s ON a.student_id = s.id
                WHERE a.date=? AND a.status='Present'
            ''', (today,)).fetchall()
        if not present:
            return jsonify({'error': 'No attendance recorded for today yet.'}), 400
        students_with_coords = []
        for s in present:
            lat, lng = get_coords(s['address'])
            students_with_coords.append({
                'name': s['name'], 'address': s['address'],
                'nearest_stop': s['nearest_stop'],
                'latitude': lat, 'longitude': lng
            })
        sorted_students = get_sorted_students(students_with_coords)
        with get_db() as db:
            absent_count = db.execute(
                "SELECT COUNT(*) FROM attendance WHERE date=? AND status='Absent'", (today,)
            ).fetchone()[0]
        return jsonify({
            'students': sorted_students,
            'bus_path': ['School'] + [s['nearest_stop'] for s in sorted_students],
            'absent_count': absent_count
        })
    except BusLogicError as e:
        return jsonify({'error': str(e)}), 500

# ── Users ──────────────────────────────────────────────────────────────────────

@app.route('/users')
@login_required
@admin_required
def manage_users():
    with get_db() as db:
        users = db.execute('SELECT id, username, role FROM users').fetchall()
    return render_template('users.html', users=users)

@app.route('/add_user', methods=['POST'])
@login_required
@admin_required
def add_user():
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '').strip()
    role     = request.form.get('role', 'driver')
    if not username or not password:
        flash('Username and password required.', 'error')
        return redirect(url_for('manage_users'))
    try:
        with get_db() as db:
            db.execute('INSERT INTO users (username, password, role) VALUES (?,?,?)', (username, password, role))
        flash(f'User {username} created.', 'success')
    except sqlite3.IntegrityError:
        flash('Username already exists.', 'error')
    return redirect(url_for('manage_users'))

@app.route('/delete_user/<int:user_id>', methods=['POST'])
@login_required
@admin_required
def delete_user(user_id):
    with get_db() as db:
        db.execute('DELETE FROM users WHERE id=?', (user_id,))
    flash('User removed.', 'success')
    return redirect(url_for('manage_users'))

if __name__ == '__main__':
    app.run(debug=True)
