import pytest
import sqlite3
import os
import db

@pytest.fixture
def test_db(monkeypatch, tmp_path):
    # Use a temporary database for testing
    db_path = tmp_path / "test_emails.db"
    monkeypatch.setattr(db, 'DB_PATH', str(db_path))
    db.init_db()
    return db_path

def test_init_db(test_db):
    conn = sqlite3.connect(test_db)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='emails'")
    table_exists = cursor.fetchone()
    conn.close()
    assert table_exists is not None

def test_insert_and_get_emails(test_db):
    email_id = db.insert_email("Default", "test@example.com", "Test Subject", "Test Snippet")
    assert email_id == 1
    
    emails = db.get_all_emails()
    assert len(emails) == 1
    
    email = emails[0]
    # Check the fields
    assert email[1] == "Default"
    assert email[2] == "test@example.com"
    assert email[3] == "Test Subject"
    assert email[4] == "Test Snippet"

def test_multiple_tasks_per_profile(test_db):
    assert db.get_tasks("Default") == []

    id1 = db.add_task("Default", "https://example.com", 15)
    id2 = db.add_task("Default", "https://test.com", 30)
    db.add_task("Profile 1", "https://other.com", 5)

    tasks = db.get_tasks("Default")
    assert [t["id"] for t in tasks] == [id1, id2]
    assert tasks[0]["url"] == "https://example.com"
    assert tasks[1]["timer"] == 30
    assert len(db.get_tasks()) == 3

    # Update task
    db.update_task(id1, "https://changed.com", 10)
    t = db.get_task(id1)
    assert t["url"] == "https://changed.com"
    assert t["timer"] == 10

    # Delete task
    db.delete_task(id2)
    assert len(db.get_tasks("Default")) == 1

def test_due_tasks(test_db):
    # Setup some tasks
    id1 = db.add_task("Default", "https://example.com", 15, prompt="check emails", ai_provider="gemini")
    db.add_task("Profile 1", "https://test.com", 0) # No timer
    
    due = db.get_due_tasks()
    # Task should be due immediately since last_run is null
    assert due == [(id1, "Default", "https://example.com", "check emails", "gemini")]
    
    # Update last run
    db.update_last_run(id1)
    # Shouldn't be due immediately after update
    assert db.get_due_tasks() == []

def test_app_settings(test_db):
    # Setting and getting configuration
    db.set_setting("gemini_api_key", "custom-mock-key-123")
    assert db.get_setting("gemini_api_key") == "custom-mock-key-123"

def test_app_settings(test_db):
    # Setting and getting configuration
    db.set_setting("gemini_api_key", "custom-mock-key-123")
    assert db.get_setting("gemini_api_key") == "custom-mock-key-123"

def test_task_prompt_and_response(test_db):
    tid = db.add_task("Default", "https://mail.google.com", 0, prompt="last 20 min ki email batao")
    t = db.get_task(tid)
    assert t["prompt"] == "last 20 min ki email batao"
    assert t["last_response"] == ""

    db.update_task_response(tid, "Ali ne email bheji thi.")
    t_updated = db.get_task(tid)
    assert t_updated["last_response"] == "Ali ne email bheji thi."
    assert t_updated["last_response_time"] is not None

def test_deleted_tasks_do_not_come_back(test_db):
    # Simulate an old database that still has rows in the legacy profile_tasks table
    conn = sqlite3.connect(test_db)
    conn.execute("PRAGMA user_version = 0")
    conn.execute("DELETE FROM tasks")
    conn.execute("INSERT INTO profile_tasks (profile_dir, task_url, timer_minutes) VALUES ('Default', 'https://old.com', 5)")
    conn.commit()
    conn.close()

    db.init_db()  # migrates once
    tasks = db.get_tasks()
    assert [t["url"] for t in tasks] == ["https://old.com"]

    db.delete_task(tasks[0]["id"])
    db.init_db()  # page refresh must NOT re-import the old row
    assert db.get_tasks() == []

def test_stop_and_start_task(test_db):
    id1 = db.add_task("Default", "https://example.com", 15)

    # Stopped task is never due
    db.set_task_enabled(id1, False)
    assert db.get_task(id1)["enabled"] is False
    assert db.get_due_tasks() == []

    # Starting again resets the timer so it doesn't fire instantly
    db.set_task_enabled(id1, True)
    assert db.get_task(id1)["enabled"] is True
    assert db.get_due_tasks() == []
