import sqlite3
import datetime
import os

DB_PATH = os.path.join(os.path.dirname(__file__), 'emails.db')

def get_connection():
    return sqlite3.connect(DB_PATH)

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS emails (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_dir TEXT,
            sender TEXT,
            subject TEXT,
            snippet TEXT,
            timestamp DATETIME
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS profile_tasks (
            profile_dir TEXT PRIMARY KEY,
            task_url TEXT,
            timer_minutes INTEGER DEFAULT 0,
            last_run DATETIME
        )
    ''')
    # For backward compatibility if the table already exists without new columns
    try:
        cursor.execute('ALTER TABLE profile_tasks ADD COLUMN timer_minutes INTEGER DEFAULT 0')
        cursor.execute('ALTER TABLE profile_tasks ADD COLUMN last_run DATETIME')
    except sqlite3.OperationalError:
        pass # Columns already exist

    # New table: multiple tasks per profile, each with its own timer and on/off state
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_dir TEXT NOT NULL,
            task_url TEXT NOT NULL,
            timer_minutes INTEGER DEFAULT 0,
            enabled INTEGER DEFAULT 1,
            last_run DATETIME,
            prompt TEXT DEFAULT '',
            last_response TEXT DEFAULT '',
            last_response_time DATETIME,
            ai_provider TEXT DEFAULT 'ollama'
        )
    ''')
    try:
        cursor.execute("ALTER TABLE tasks ADD COLUMN prompt TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute("ALTER TABLE tasks ADD COLUMN last_response TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute("ALTER TABLE tasks ADD COLUMN last_response_time DATETIME")
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute("ALTER TABLE tasks ADD COLUMN ai_provider TEXT DEFAULT 'ollama'")
    except sqlite3.OperationalError:
        pass

    # App settings table for API keys and global configs
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    ''')
    # If GEMINI_API_KEY environment variable is set, sync it to settings if not already present
    env_gemini = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_gemini:
        cursor.execute("SELECT value FROM app_settings WHERE key = 'gemini_api_key'")
        if not cursor.fetchone():
            cursor.execute("INSERT INTO app_settings (key, value) VALUES ('gemini_api_key', ?)", (env_gemini,))

    # One-time migration of old single-task-per-profile rows into the new table.
    # Guarded by PRAGMA user_version so it never runs again (otherwise deleting all
    # tasks would make the old rows re-appear on the next page refresh).
    cursor.execute('PRAGMA user_version')
    if cursor.fetchone()[0] < 1:
        cursor.execute('SELECT COUNT(*) FROM tasks')
        if cursor.fetchone()[0] == 0:
            cursor.execute('''
                INSERT INTO tasks (profile_dir, task_url, timer_minutes, enabled, last_run)
                SELECT profile_dir, task_url, COALESCE(timer_minutes, 0), 1, last_run
                FROM profile_tasks WHERE task_url IS NOT NULL AND task_url != ''
            ''')
        cursor.execute('DELETE FROM profile_tasks')
        cursor.execute('PRAGMA user_version = 1')
        
    conn.commit()
    conn.close()

DEFAULT_TASK_URL = "https://mail.google.com/mail/u/0/#inbox"

def get_setting(key, default=None):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT value FROM app_settings WHERE key = ?', (key,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else default

def set_setting(key, value):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO app_settings (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
    ''', (key, str(value)))
    conn.commit()
    conn.close()

def _task_row_to_dict(row):
    return {
        "id": row[0],
        "profile": row[1],
        "url": row[2],
        "timer": row[3] or 0,
        "enabled": bool(row[4]),
        "last_run": row[5],
        "prompt": row[6] or "" if len(row) > 6 else "",
        "last_response": row[7] or "" if len(row) > 7 else "",
        "last_response_time": row[8] if len(row) > 8 else None,
        "ai_provider": row[9] or "ollama" if len(row) > 9 else "ollama",
    }

def add_task(profile_dir, task_url, timer_minutes=0, enabled=True, prompt="", ai_provider="ollama"):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO tasks (profile_dir, task_url, timer_minutes, enabled, prompt, ai_provider)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (profile_dir, task_url, int(timer_minutes), 1 if enabled else 0, prompt or "", ai_provider or "ollama"))
    task_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return task_id

def get_tasks(profile_dir=None):
    conn = get_connection()
    cursor = conn.cursor()
    query = 'SELECT id, profile_dir, task_url, timer_minutes, enabled, last_run, prompt, last_response, last_response_time, ai_provider FROM tasks'
    if profile_dir is None:
        cursor.execute(query + ' ORDER BY id')
    else:
        cursor.execute(query + ' WHERE profile_dir = ? ORDER BY id', (profile_dir,))
    rows = cursor.fetchall()
    conn.close()
    return [_task_row_to_dict(r) for r in rows]

def get_task(task_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT id, profile_dir, task_url, timer_minutes, enabled, last_run, prompt, last_response, last_response_time, ai_provider FROM tasks WHERE id = ?', (task_id,))
    row = cursor.fetchone()
    conn.close()
    return _task_row_to_dict(row) if row else None

def update_task(task_id, task_url, timer_minutes, profile_dir=None, prompt=None, ai_provider=None):
    conn = get_connection()
    cursor = conn.cursor()
    fields = ['task_url = ?', 'timer_minutes = ?']
    vals = [task_url, int(timer_minutes)]
    if profile_dir:
        fields.append('profile_dir = ?')
        vals.append(profile_dir)
    if prompt is not None:
        fields.append('prompt = ?')
        vals.append(prompt)
    if ai_provider is not None:
        fields.append('ai_provider = ?')
        vals.append(ai_provider)
    vals.append(task_id)
    cursor.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?", tuple(vals))
    conn.commit()
    conn.close()

def update_task_response(task_id, response_text):
    conn = get_connection()
    cursor = conn.cursor()
    timestamp = datetime.datetime.now().isoformat()
    cursor.execute('UPDATE tasks SET last_response = ?, last_response_time = ? WHERE id = ?',
                   (response_text, timestamp, task_id))
    conn.commit()
    conn.close()

def set_task_enabled(task_id, enabled):
    """Start (enabled=True) or stop (enabled=False) a task's timer."""
    conn = get_connection()
    cursor = conn.cursor()
    if enabled:
        # Reset last_run so the timer counts from now instead of firing instantly
        cursor.execute('UPDATE tasks SET enabled = 1, last_run = ? WHERE id = ?',
                       (datetime.datetime.now().isoformat(), task_id))
    else:
        cursor.execute('UPDATE tasks SET enabled = 0 WHERE id = ?', (task_id,))
    conn.commit()
    conn.close()

def delete_task(task_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM tasks WHERE id = ?', (task_id,))
    conn.commit()
    conn.close()

def update_last_run(task_id):
    conn = get_connection()
    cursor = conn.cursor()
    timestamp = datetime.datetime.now().isoformat()
    cursor.execute('UPDATE tasks SET last_run = ? WHERE id = ?', (timestamp, task_id))
    conn.commit()
    conn.close()

def get_due_tasks():
    """Returns a list of (task_id, profile_dir, task_url, prompt, ai_provider) for enabled tasks whose timer has elapsed."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT id, profile_dir, task_url, timer_minutes, last_run, prompt, ai_provider FROM tasks WHERE enabled = 1 AND timer_minutes > 0')
    rows = cursor.fetchall()
    conn.close()
    
    due_tasks = []
    now = datetime.datetime.now()
    for row in rows:
        task_id, profile_dir, task_url, timer_minutes, last_run, prompt, ai_provider = row
        
        if not last_run:
            due_tasks.append((task_id, profile_dir, task_url, prompt or "", ai_provider or "ollama"))
            continue
            
        try:
            last_run_time = datetime.datetime.fromisoformat(last_run)
            if now - last_run_time >= datetime.timedelta(minutes=timer_minutes):
                due_tasks.append((task_id, profile_dir, task_url, prompt or "", ai_provider or "ollama"))
        except ValueError:
            due_tasks.append((task_id, profile_dir, task_url, prompt or "", ai_provider or "ollama"))
            
    return due_tasks

def insert_email(profile_dir, sender, subject, snippet):
    conn = get_connection()
    cursor = conn.cursor()
    timestamp = datetime.datetime.now().isoformat()
    cursor.execute('''
        INSERT INTO emails (profile_dir, sender, subject, snippet, timestamp)
        VALUES (?, ?, ?, ?, ?)
    ''', (profile_dir, sender, subject, snippet, timestamp))
    email_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return email_id

def get_all_emails():
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM emails ORDER BY timestamp DESC')
    rows = cursor.fetchall()
    conn.close()
    return rows

if __name__ == '__main__':
    init_db()
    print("Database initialized.")
