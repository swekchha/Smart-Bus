"""
Smart opt-out parent notification system.
- SMS sent to all parents: "Reply NO to cancel"
- No reply = riding (default)
- Parent texts back NO → app marks them not riding
- Twilio webhook at /sms/reply handles incoming replies
"""
import os
import sqlite3
import secrets
from datetime import datetime, date, timedelta

DEMO_MODE = not bool(os.environ.get('TWILIO_SID'))

def get_db():
    db = sqlite3.connect('smart_bus.db')
    db.row_factory = sqlite3.Row
    return db

def init_notification_tables():
    with get_db() as db:
        db.executescript('''
            CREATE TABLE IF NOT EXISTS bus_schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                departure_time TEXT NOT NULL,
                date TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS ride_confirmations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                token TEXT UNIQUE NOT NULL,
                status TEXT DEFAULT 'riding',
                responded_at TEXT,
                sms_sent INTEGER DEFAULT 0,
                sms_sent_at TEXT,
                FOREIGN KEY (student_id) REFERENCES students(id),
                UNIQUE(student_id, date)
            );
        ''')

init_notification_tables()

# ── Schedule helpers ──────────────────────────────────────────────────────────

def get_departure_time(for_date: str):
    with get_db() as db:
        row = db.execute(
            'SELECT departure_time FROM bus_schedule WHERE date=?', (for_date,)
        ).fetchone()
    if not row:
        return None
    return datetime.strptime(f"{for_date} {row['departure_time']}", '%Y-%m-%d %H:%M')

def get_deadline(for_date: str):
    dep = get_departure_time(for_date)
    return dep - timedelta(minutes=45) if dep else None

def is_past_deadline(for_date: str) -> bool:
    deadline = get_deadline(for_date)
    return datetime.now() > deadline if deadline else False

def minutes_until_deadline(for_date: str):
    deadline = get_deadline(for_date)
    if not deadline:
        return None
    return max(0, int((deadline - datetime.now()).total_seconds() // 60))

def generate_token(student_id: int, for_date: str) -> str:
    with get_db() as db:
        existing = db.execute(
            'SELECT token FROM ride_confirmations WHERE student_id=? AND date=?',
            (student_id, for_date)
        ).fetchone()
        if existing:
            return existing['token']
        token = secrets.token_urlsafe(16)
        db.execute(
            'INSERT INTO ride_confirmations (student_id, date, token, status) VALUES (?,?,?,?)',
            (student_id, for_date, token, 'riding')
        )
    return token

# ── SMS ───────────────────────────────────────────────────────────────────────

def send_sms(to_number: str, message: str) -> dict:
    if DEMO_MODE:
        print(f"\n📱 [DEMO SMS → {to_number}]\n{message}\n{'─'*50}")
        return {'success': True, 'demo': True}
    try:
        from twilio.rest import Client
        client = Client(os.environ['TWILIO_SID'], os.environ['TWILIO_TOKEN'])
        msg = client.messages.create(
            body=message,
            from_=os.environ['TWILIO_FROM'],
            to=to_number
        )
        return {'success': True, 'sid': msg.sid}
    except Exception as e:
        return {'success': False, 'error': str(e)}

def send_all_notifications(for_date: str) -> dict:
    """Send opt-out SMS to all parents. No reply = riding."""
    deadline = get_deadline(for_date)
    if not deadline:
        return {'success': False, 'error': 'Set departure time first'}

    deadline_str = deadline.strftime('%I:%M %p')
    dep_time     = get_departure_time(for_date)
    dep_str      = dep_time.strftime('%I:%M %p') if dep_time else 'morning'

    with get_db() as db:
        students = db.execute(
            'SELECT id, name, parent_contact FROM students '
            'WHERE parent_contact IS NOT NULL AND parent_contact != ""'
        ).fetchall()

    results = {'sent': [], 'failed': [], 'skipped': []}

    for s in students:
        # Don't re-send
        with get_db() as db:
            already = db.execute(
                'SELECT sms_sent FROM ride_confirmations WHERE student_id=? AND date=? AND sms_sent=1',
                (s['id'], for_date)
            ).fetchone()
        if already:
            results['skipped'].append(s['name'])
            continue

        generate_token(s['id'], for_date)  # ensure row exists

        message = (
            f"Hi! 👋 This is SmartBus.\n\n"
            f"{s['name']} is scheduled for bus pickup tomorrow at {dep_str}.\n\n"
            f"✅ No action needed if they're riding.\n\n"
            f"❌ Not riding? Reply NO before {deadline_str} and we'll remove them from the route.\n\n"
            f"— SmartBus 🚌"
        )

        result = send_sms(s['parent_contact'], message)
        if result['success']:
            with get_db() as db:
                db.execute(
                    'UPDATE ride_confirmations SET sms_sent=1, sms_sent_at=? WHERE student_id=? AND date=?',
                    (datetime.now().isoformat(), s['id'], for_date)
                )
            results['sent'].append(s['name'])
        else:
            results['failed'].append({'name': s['name'], 'error': result.get('error', 'Unknown')})

    return results

# ── Handle incoming "NO" reply from parent ────────────────────────────────────

def handle_sms_reply(from_number: str, body: str) -> str:
    """
    Called by Twilio webhook when a parent replies.
    Matches phone number to student, marks not_riding if they said NO.
    Returns SMS reply text to send back.
    """
    today = date.today().isoformat()
    body  = body.strip().upper()

    # Normalize number — strip spaces/dashes for matching
    clean_number = ''.join(filter(str.isdigit, from_number))

    with get_db() as db:
        # Find student whose parent_contact matches this number
        students = db.execute('SELECT id, name, parent_contact FROM students').fetchall()

    matched = None
    for s in students:
        contact = s['parent_contact'] or ''
        if ''.join(filter(str.isdigit, contact)) == clean_number:
            matched = s
            break

    if not matched:
        return "Sorry, we couldn't find your number in our system. Please contact the school directly."

    # Check if they said NO (accept: no, No, NO, nope, n)
    is_cancel = body in ('NO', 'N', 'NOPE', 'CANCEL', 'NOT RIDING')

    if not is_cancel:
        return (
            f"Hi! To cancel {matched['name']}'s ride, reply NO. "
            f"No action needed if they're riding. — SmartBus 🚌"
        )

    if is_past_deadline(today):
        return (
            f"Sorry, the cancellation deadline has passed for today. "
            f"Please contact the school directly. — SmartBus 🚌"
        )

    # Mark as not riding
    with get_db() as db:
        existing = db.execute(
            'SELECT status FROM ride_confirmations WHERE student_id=? AND date=?',
            (matched['id'], today)
        ).fetchone()

        if existing and existing['status'] == 'not_riding':
            return f"{matched['name']}'s ride is already cancelled for today. — SmartBus 🚌"

        # Update or insert
        if existing:
            db.execute(
                "UPDATE ride_confirmations SET status='not_riding', responded_at=? WHERE student_id=? AND date=?",
                (datetime.now().isoformat(), matched['id'], today)
            )
        else:
            token = secrets.token_urlsafe(16)
            db.execute(
                "INSERT INTO ride_confirmations (student_id, date, token, status, responded_at) VALUES (?,?,?,?,?)",
                (matched['id'], today, token, 'not_riding', datetime.now().isoformat())
            )

    return (
        f"Got it! ✅ {matched['name']} has been removed from tomorrow's bus route. "
        f"Have a great day! — SmartBus 🚌"
    )

# ── Demo cancel (for admin panel simulation) ──────────────────────────────────

def demo_cancel_student(student_id: int, for_date: str) -> dict:
    generate_token(student_id, for_date)
    with get_db() as db:
        db.execute(
            "UPDATE ride_confirmations SET status='not_riding', responded_at=? WHERE student_id=? AND date=?",
            (datetime.now().isoformat(), student_id, for_date)
        )
        student = db.execute('SELECT name FROM students WHERE id=?', (student_id,)).fetchone()
    return {'success': True, 'student_name': student['name']}

def undo_cancel_student(student_id: int, for_date: str):
    with get_db() as db:
        db.execute(
            "UPDATE ride_confirmations SET status='riding', responded_at=NULL WHERE student_id=? AND date=?",
            (student_id, for_date)
        )

# ── Status query ──────────────────────────────────────────────────────────────

def get_todays_status(for_date: str) -> list:
    with get_db() as db:
        rows = db.execute('''
            SELECT s.id, s.name, s.parent_contact, s.grade,
                   COALESCE(rc.status, 'riding') as status,
                   rc.responded_at, rc.sms_sent, rc.sms_sent_at
            FROM students s
            LEFT JOIN ride_confirmations rc
                ON rc.student_id = s.id AND rc.date = ?
            ORDER BY s.name
        ''', (for_date,)).fetchall()
    return [dict(r) for r in rows]
