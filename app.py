import streamlit as st
import pandas as pd
import threading
import time
import datetime
import asyncio
from profiles import get_chrome_profiles, get_chrome_user_data_dir
from automation import run_automation, is_extension_installed, EXTENSION_DIR
from db import (
    init_db, insert_email, get_all_emails, add_task, get_tasks, get_task,
    update_task, set_task_enabled, delete_task, get_due_tasks, update_last_run,
    update_task_response, get_setting, set_setting, DEFAULT_TASK_URL,
)
from ai_service import get_available_ollama_models, query_gemini
from mcp_client import append_to_google_sheet

# Initialize Database on startup
init_db()

# --- Background Scheduler ---
def run_scheduler():
    user_data_dir = get_chrome_user_data_dir()
    while True:
        try:
            due_tasks = get_due_tasks()
        except Exception as e:
            print(f"Scheduler could not read tasks: {e}")
            due_tasks = []
        for task_id, profile_dir, task_url, prompt, ai_provider in due_tasks:
            try:
                # Update last_run first so it doesn't run continuously if it gets stuck
                update_last_run(task_id)
                
                result = run_automation(user_data_dir, profile_dir, task_url, prompt=prompt, task_id=task_id, ai_provider=ai_provider)
                if result.get('ai_response'):
                    update_task_response(task_id, result['ai_response'])

                if result.get('status') == 'success' and result.get('type') == 'gmail':
                    if result.get('sender'):
                        insert_email(
                            profile_dir,
                            result['sender'],
                            result['subject'],
                            result['snippet']
                        )
                        append_to_google_sheet(
                            result['sender'],
                            result['subject'],
                            result['snippet']
                        )
            except Exception as e:
                print(f"Background automation failed for task {task_id} ({profile_dir}): {e}")
                
        time.sleep(30) # Check every 30 seconds

@st.cache_resource(show_spinner=False)
def start_scheduler():
    """Starts exactly one scheduler thread per server process (not one per browser tab)."""
    t = threading.Thread(target=run_scheduler, daemon=True)
    t.start()
    return t

start_scheduler()
# -----------------------------

def format_time(iso_str):
    if not iso_str:
        return "Never"
    try:
        return datetime.datetime.fromisoformat(iso_str).strftime("%d %b %Y, %I:%M %p")
    except ValueError:
        return iso_str

def next_run_text(task):
    if not task["enabled"] or task["timer"] <= 0:
        return "-"
    if not task["last_run"]:
        return "Within 30 sec"
    try:
        nxt = datetime.datetime.fromisoformat(task["last_run"]) + datetime.timedelta(minutes=task["timer"])
    except ValueError:
        return "-"
    if nxt <= datetime.datetime.now():
        return "Within 30 sec"
    return nxt.strftime("%I:%M %p")

def execute_task_now(task, base_dir):
    """Runs a single task immediately and shows the result in the UI."""
    update_last_run(task["id"])
    prompt = task.get("prompt", "")
    ai_provider = task.get("ai_provider", "ollama")
    provider_name = "Google Gemini" if ai_provider == "gemini" else "Local Ollama"
    with st.spinner(f"Launching browser to open: {task['url']} (AI: {provider_name})..."):
        result = run_automation(base_dir, task["profile"], task["url"], prompt=prompt, task_id=task["id"], ai_provider=ai_provider)

    if result.get("ai_response"):
        update_task_response(task["id"], result["ai_response"])
        st.subheader(f"🤖 AI Response ({provider_name}):")
        st.info(result["ai_response"])

    if result.get('status') == 'success':
        if result.get('type') == 'gmail':
            st.success("Email task completed successfully!")
            if result.get('sender'):
                insert_email(task["profile"], result['sender'], result['subject'], result['snippet'])
                with st.spinner("Syncing to Google Sheets via MCP..."):
                    mcp_res = append_to_google_sheet(result['sender'], result['subject'], result['snippet'])
                st.success(f"MCP Sync: {mcp_res}")
        else:
            st.success(f"Successfully opened {result['url']}")
        if result.get('note'):
            st.info(result['note'])
        if result.get('hint'):
            st.caption(f"ℹ️ {result['hint']}")
    elif result.get('status') == 'not_logged_in':
        st.warning("Gmail is not logged in. Opened Gmail login page instead.")
    else:
        err_msg = result.get('message', 'Unknown error')
        st.error(f"Automation failed: {err_msg}. Please check the logs.")

st.set_page_config(page_title="BAuto - Browser Automation", page_icon="🤖", layout="wide")

st.title("🤖 BAuto: Browser Automation & Email Sync")
st.markdown("Automate Gmail data extraction and sync to Google Sheets seamlessly.")

# Layout
col1, col2 = st.columns([1, 2])

with col1:
    st.header("Settings")
    # Fetch profiles
    with st.spinner("Scanning for browser profiles..."):
        profiles, base_dir = get_chrome_profiles()
    
    if not profiles:
        st.warning(f"No profiles found in {base_dir}. Ensure Chrome is installed.")
        profile_options = {"Default": "Default"}
    else:
        profile_options = profiles

    def profile_label(p):
        return profile_options.get(p, p)

    # --- AI Settings (Ollama & Google Gemini API) ---
    with st.expander("🔑 AI Settings (Ollama & Google Gemini API)", expanded=False):
        st.markdown("**Google Gemini API Key (Paid / Personal Key)**")
        saved_gemini_key = get_setting("gemini_api_key", os.environ.get("GEMINI_API_KEY", ""))
        gemini_input = st.text_input("Gemini API Key", value=saved_gemini_key, type="password", key="gemini_key_input")
        col_k1, col_k2 = st.columns(2)
        with col_k1:
            if st.button("💾 Save Key", key="btn_save_gemini_key", use_container_width=True):
                set_setting("gemini_api_key", gemini_input.strip())
                st.success("Gemini API Key saved successfully!")
                st.rerun()
        with col_k2:
            if st.button("🧪 Test Gemini", key="btn_test_gemini", use_container_width=True):
                with st.spinner("Connecting to Google Gemini API..."):
                    test_reply = query_gemini("Salam! Test response do ek mukhtasar line mein.", api_key=gemini_input.strip())
                    if "Error" in test_reply or "error" in test_reply:
                        st.error(test_reply)
                    else:
                        st.success(f"Connected! Reply: {test_reply}")

        st.markdown("---")
        ollama_models = get_available_ollama_models()
        if ollama_models:
            st.success(f"🦙 Local Ollama Active: **{', '.join(ollama_models)}**")
        else:
            st.warning("⚠️ Local Ollama not detected on localhost:11434.")

    # --- Extension setup (closes old same-URL tabs before opening new) ---
    with st.expander("🧩 Tab Helper Extension (close old tab & extract live page data)", expanded=False):
        st.markdown(
            "Agar Chrome pehle se khula ho, to yeh extension usi profile mein **same URL ka purana tab "
            "band karke** naya tab kholta hai aur page data extract karta hai:\n"
            "1. Us profile mein `chrome://extensions` kholein\n"
            "2. **Developer mode** ON karein\n"
            "3. **Load unpacked** dabayein aur yeh folder select karein (ya agar pehle se installed hai to **🔄 Reload** dabayein):"
        )
        st.code(EXTENSION_DIR, language=None)
        st.info("💡 **Tip:** Jab bhi code update ho, `chrome://extensions` par ja kar extension card par 🔄 **Reload** zaroor karein!")
        for p in profile_options:
            ok = is_extension_installed(base_dir, p)
            st.write(f"{'✅' if ok else '❌'} {profile_label(p)}")
        if st.button("🔄 Refresh status", key="ext_refresh"):
            st.rerun()

    # --- Add new task (profile is chosen here, it does NOT change existing tasks) ---
    with st.expander("➕ Add New Task", expanded=True):
        with st.form("add_task_form", clear_on_submit=True):
            new_profile = st.selectbox(
                "Browser Profile for this task",
                options=list(profile_options.keys()),
                format_func=profile_label,
            )
            new_url = st.text_input(
                "Task Website URL",
                value=DEFAULT_TASK_URL,
                help="URL to open (e.g. https://mail.google.com/mail/u/0/#inbox or any custom website)"
            )
            new_prompt = st.text_area(
                "Task Prompt (in your native language)",
                placeholder="e.g. inbox last 20 min my jo email ai hai mujy batao",
                help="Aap Roman Urdu ya kisi bhi zuban mein prompt de sakte hain. AI page dekh kar jawab dega."
            )
            new_ai_provider = st.radio(
                "AI Engine for this task",
                options=["ollama", "gemini"],
                format_func=lambda x: "🦙 Local Ollama (Free / Offline)" if x == "ollama" else "💎 Google Gemini API (Key / Fast)",
                horizontal=True
            )
            new_timer = st.number_input(
                "Timer (minutes)",
                min_value=0,
                value=0,
                help="How often to run this task in the background. 0 means manual only."
            )
            if st.form_submit_button("💾 Save Task", type="primary"):
                if new_url.strip():
                    add_task(new_profile, new_url.strip(), new_timer, prompt=new_prompt.strip(), ai_provider=new_ai_provider)
                    st.session_state["flash"] = f"Task added for profile: {profile_label(new_profile)}"
                    st.rerun()
                else:
                    st.error("URL cannot be empty.")

    if st.session_state.get("flash"):
        st.success(st.session_state.pop("flash"))

    # --- All tasks, from every profile ---
    all_tasks = get_tasks()
    st.subheader(f"All Tasks ({len(all_tasks)})")

    profiles_with_tasks = list(dict.fromkeys(t["profile"] for t in all_tasks))
    filter_choice = st.selectbox(
        "Show tasks of",
        options=["__all__"] + profiles_with_tasks,
        format_func=lambda x: "All profiles" if x == "__all__" else profile_label(x),
        key="task_filter",
    )
    tasks = all_tasks if filter_choice == "__all__" else [t for t in all_tasks if t["profile"] == filter_choice]

    running_tasks = [t for t in tasks if t["enabled"] and t["timer"] > 0]
    if running_tasks:
        if st.button(f"⏹ Stop All Timers ({len(running_tasks)})", key="stop_all"):
            for t in running_tasks:
                set_task_enabled(t["id"], False)
            st.rerun()

    if not tasks:
        st.info("No tasks yet. Add one above.")

    run_now_task = None
    for task in tasks:
        tid = task["id"]
        with st.container(border=True):
            if task["timer"] <= 0:
                status = "⚪ Manual only"
            elif task["enabled"]:
                status = f"🟢 Running — every {task['timer']} min"
            else:
                status = f"🔴 Stopped — every {task['timer']} min"

            task_ai = task.get("ai_provider", "ollama")
            provider_badge = "💎 Gemini API" if task_ai == "gemini" else "🦙 Ollama"
            st.markdown(f"👤 **{profile_label(task['profile'])}** &nbsp;|&nbsp; `{provider_badge}`  \n🔗 {task['url']}")
            if task.get("prompt"):
                st.markdown(f"💬 **Prompt:** *{task['prompt']}*")
            st.caption(f"{status}  |  Last run: {format_time(task['last_run'])}  |  Next run: {next_run_text(task)}")

            if task.get("last_response"):
                with st.expander(f"🤖 Latest AI Answer ({provider_badge})", expanded=False):
                    st.markdown(task["last_response"])
                    if task.get("last_response_time"):
                        st.caption(f"🕒 Answered: {format_time(task['last_response_time'])}")

            b1, b2, b3 = st.columns(3)
            with b1:
                if task["timer"] > 0:
                    if task["enabled"]:
                        if st.button("⏹ Stop", key=f"stop_{tid}", use_container_width=True):
                            set_task_enabled(tid, False)
                            st.rerun()
                    else:
                        if st.button("▶ Start", key=f"start_{tid}", use_container_width=True):
                            set_task_enabled(tid, True)
                            st.rerun()
            with b2:
                if st.button("🚀 Run Now", key=f"run_{tid}", use_container_width=True):
                    run_now_task = task
            with b3:
                if st.button("🗑 Delete", key=f"del_{tid}", use_container_width=True):
                    delete_task(tid)
                    st.rerun()

            with st.expander("✏️ Edit"):
                with st.form(f"edit_task_{tid}"):
                    edit_opts = list(profile_options.keys())
                    if task["profile"] not in edit_opts:
                        edit_opts.append(task["profile"])
                    e_profile = st.selectbox("Browser Profile", options=edit_opts,
                                             index=edit_opts.index(task["profile"]),
                                             format_func=profile_label)
                    e_url = st.text_input("Task Website URL", value=task["url"])
                    e_prompt = st.text_area("Task Prompt", value=task.get("prompt", ""))
                    e_ai_provider = st.radio(
                        "AI Engine",
                        options=["ollama", "gemini"],
                        index=1 if task.get("ai_provider") == "gemini" else 0,
                        format_func=lambda x: "🦙 Local Ollama" if x == "ollama" else "💎 Google Gemini API",
                        key=f"edit_ai_prov_{tid}",
                        horizontal=True
                    )
                    e_timer = st.number_input("Timer (minutes)", min_value=0, value=int(task["timer"]))
                    if st.form_submit_button("Update"):
                        update_task(tid, e_url.strip() or task["url"], e_timer, profile_dir=e_profile, prompt=e_prompt.strip(), ai_provider=e_ai_provider)
                        st.rerun()

    if run_now_task:
        st.markdown("---")
        fresh = get_task(run_now_task["id"]) or run_now_task
        execute_task_now(fresh, base_dir)

with col2:
    st.header("Automation History")
    
    history_data = get_all_emails()
    
    if not history_data:
        st.info("No automation history yet. Run an automation to see results here.")
    else:
        # Columns: id, profile_dir, sender, subject, snippet, timestamp
        df = pd.DataFrame(history_data, columns=["ID", "Profile", "Sender", "Subject", "Snippet", "Timestamp"])
        
        # Display as a dataframe
        st.dataframe(
            df.drop(columns=["ID"]),
            use_container_width=True,
            hide_index=True
        )
