from playwright.sync_api import sync_playwright
import os
import sys
import json
import time
import shutil
import subprocess
from urllib.parse import quote
from receiver import start_receiver, wait_for_page_content
from ai_service import query_ai

# Folder of the "BAuto Tab Helper" Chrome extension (load it unpacked in each profile)
EXTENSION_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'chrome_extension')
# Reserved ".invalid" TLD – never resolves; the extension intercepts it
MARKER_HOST = "bauto.invalid"


def is_extension_installed(user_data_dir, profile_dir):
    """
    Checks the profile's preference files to see whether the BAuto Tab Helper
    extension is loaded (unpacked from EXTENSION_DIR) and enabled.
    """
    profile_path = os.path.join(user_data_dir or '', profile_dir or 'Default')
    target = os.path.normcase(os.path.abspath(EXTENSION_DIR))
    for fname in ('Secure Preferences', 'Preferences'):
        path = os.path.join(profile_path, fname)
        if not os.path.exists(path):
            continue
        try:
            with open(path, 'r', encoding='utf-8') as f:
                prefs = json.load(f)
        except Exception:
            continue
        settings = prefs.get('extensions', {}).get('settings', {}) or {}
        for ext in settings.values():
            ext_path = ext.get('path')
            if not ext_path:
                continue
            if os.path.normcase(os.path.abspath(ext_path)) != target:
                continue
            if ext.get('disable_reasons'):
                return False
            if ext.get('state') == 0:
                return False
            return True
    return False


def _find_chrome_exe():
    """Locate the Chrome executable on this machine."""
    candidates = []
    if sys.platform == 'win32':
        for env in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'):
            base = os.environ.get(env)
            if base:
                candidates.append(os.path.join(base, 'Google', 'Chrome', 'Application', 'chrome.exe'))
    elif sys.platform == 'darwin':
        candidates.append('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    for c in candidates:
        if os.path.exists(c):
            return c
    for name in ('chrome', 'google-chrome', 'google-chrome-stable', 'chromium'):
        found = shutil.which(name)
        if found:
            return found
    return None


def _is_chrome_running():
    """Return True if a Chrome process is already running."""
    try:
        if sys.platform == 'win32':
            out = subprocess.run(
                ['tasklist', '/FI', 'IMAGENAME eq chrome.exe', '/NH'],
                capture_output=True, text=True,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            ).stdout
            return 'chrome.exe' in out.lower()
        out = subprocess.run(['pgrep', '-f', 'chrome'], capture_output=True, text=True).stdout
        return bool(out.strip())
    except Exception:
        return False


def _open_in_existing_chrome(user_data_dir, profile_dir, url, task_id="default"):
    """
    Opens the URL as a new tab in the already-running Chrome session
    (for the given profile). Chrome forwards the request to the running
    instance, so a new tab appears in the existing window.

    If the BAuto Tab Helper extension is installed in that profile, the URL is
    routed through it so that older tabs with the same URL are closed first,
    and page content is sent back for AI processing.
    Returns True if the extension handled it.
    """
    chrome = _find_chrome_exe()
    if not chrome:
        raise RuntimeError("Chrome executable not found")
    use_ext = is_extension_installed(user_data_dir, profile_dir)
    open_url = f"http://{MARKER_HOST}/?url={quote(url, safe='')}&task_id={quote(str(task_id), safe='')}" if use_ext else url
    cmd = [chrome]
    if user_data_dir:
        cmd.append(f'--user-data-dir={user_data_dir}')
    if profile_dir:
        cmd.append(f'--profile-directory={profile_dir}')
    cmd.append(open_url)
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return use_ext


def _existing_browser_result(user_data_dir, profile_dir, task_url, task_id="default", prompt="", ai_provider="ollama"):
    start_receiver()
    used_ext = _open_in_existing_chrome(user_data_dir, profile_dir, task_url, task_id=task_id)
    result = {
        "type": "custom",
        "status": "success",
        "url": task_url,
    }
    if not used_ext:
        result["hint"] = ("BAuto Tab Helper extension is not installed in this profile, "
                          "so old tabs with the same URL were not closed and live page text could not be extracted.")
    if "mail.google.com" in task_url:
        result["note"] = ("Chrome was already open, so the URL was opened in a new tab.")

    # If user provided an AI prompt, wait for page data from extension and query AI
    if prompt:
        page_content = wait_for_page_content(task_id, timeout=25)
        if page_content:
            ai_ans = query_ai(ai_provider, prompt, page_context=page_content)
            result["ai_response"] = ai_ans
        else:
            if used_ext:
                result["ai_response"] = (
                    "Tab khul gaya hai, lekin extension se page data aane mein timeout ho gaya.\n\n"
                    "⚠️ **Zaroori Step:** Chrome mein `chrome://extensions` open karein aur **BAuto Tab Helper** "
                    "ke card par 🔄 **Reload** button dabayein taake extension ka updated v1.2 code load ho sake!"
                )
            else:
                result["ai_response"] = (
                    "Chrome already open hai aur is profile mein Tab Helper extension install nahi hai. "
                    "Kripya Settings se extension install karein ya Chrome ko band karke run karein."
                )
    return result


def run_automation(user_data_dir, profile_dir, task_url, prompt="", task_id="default", ai_provider="ollama"):
    """
    Launches Chrome or uses existing session, navigates to the task_url.
    Extracts page content (e.g. Gmail inbox or website text), and if a prompt
    is provided, queries the selected AI engine (local Ollama or Google Gemini API)
    to answer the user's prompt in their native language.
    
    Returns a dict with 'type', 'status', 'ai_response', and other data if applicable.
    """
    # Format url correctly
    if not task_url.startswith('http://') and not task_url.startswith('https://'):
        task_url = 'https://' + task_url

    # Playwright cannot attach to a Chrome that is already using this User Data dir
    # ("Opening in existing browser session"). Open a new tab in that window instead.
    if _is_chrome_running():
        try:
            return _existing_browser_result(user_data_dir, profile_dir, task_url, task_id=task_id, prompt=prompt, ai_provider=ai_provider)
        except Exception as e:
            return {"type": "error", "status": "error", "message": str(e)}

    try:
        with sync_playwright() as p:
            args = []
            if profile_dir and profile_dir != 'Default':
                 args.append(f'--profile-directory={profile_dir}')
                 
            try:
                browser = p.chromium.launch_persistent_context(
                    user_data_dir=user_data_dir,
                    channel="chrome",
                    headless=False,
                    args=args,
                    no_viewport=True,
                )
            except Exception as launch_err:
                # Chrome may have been started in the meantime – fall back to a new tab
                if "existing browser session" in str(launch_err).lower() or _is_chrome_running():
                    return _existing_browser_result(user_data_dir, profile_dir, task_url, task_id=task_id, prompt=prompt, ai_provider=ai_provider)
                raise
            
            # Use the existing page to prevent an about:blank tab from hiding our work
            page = browser.pages[0] if browser.pages else browser.new_page()
                
            # If not a specific gmail inbox url, just go there and extract page text
            if "mail.google.com" not in task_url:
                page.goto(task_url)
                page.wait_for_load_state('domcontentloaded')
                time.sleep(2) 
                page_text = page.inner_text("body")[:10000] if page.locator("body").count() > 0 else ""
                
                ai_ans = ""
                if prompt:
                    ai_ans = query_ai(ai_provider, prompt, page_context=page_text)
                    
                browser.close()
                return {
                    "type": "custom",
                    "status": "success",
                    "url": task_url,
                    "ai_response": ai_ans
                }

            # Go to Gmail
            page.goto("https://mail.google.com/")
            page.wait_for_load_state('domcontentloaded')
            time.sleep(2) # Wait for potential redirect if not logged in
            
            if "accounts.google.com" in page.url or "v2/identifier" in page.url:
                # Not logged in
                return {
                    "type": "gmail",
                    "status": "not_logged_in"
                }
            
            # We can wait for the table row that contains emails.
            try:
                page.wait_for_selector("table.F.cf.zt tbody tr", timeout=15000)
            except Exception:
                # Check again if redirected to login
                if "accounts.google.com" in page.url:
                    return {
                        "type": "gmail",
                        "status": "not_logged_in"
                    }
                return {
                    "type": "gmail",
                    "status": "error",
                    "message": "Inbox not found"
                }
            
            # We add a small sleep to ensure dynamic elements have settled.
            time.sleep(2)
            
            # Extract emails
            rows = page.locator("table.F.cf.zt tbody tr")
            total_rows = min(rows.count(), 25)
            email_items = []
            first_sender = "Unknown Sender"
            first_subject = "No Subject"
            first_snippet = "No Snippet"
            
            for i in range(total_rows):
                r = rows.nth(i)
                sender_el = r.locator("span.bA4 span.yP, span.bA4 span.zF, .yX span").first
                sender = sender_el.inner_text() if sender_el.count() > 0 else "Unknown Sender"
                
                subject_el = r.locator("span.bog").first
                subject = subject_el.inner_text() if subject_el.count() > 0 else "No Subject"
                
                snippet_el = r.locator("span.y2").first
                snippet = snippet_el.inner_text() if snippet_el.count() > 0 else "No Snippet"
                
                time_el = r.locator(".xW.xY span[title], .xW span, .xW").first
                t_str = ""
                if time_el.count() > 0:
                    t_str = time_el.get_attribute("title") or time_el.inner_text()
                    
                if i == 0:
                    first_sender, first_subject, first_snippet = sender, subject, snippet
                    
                email_items.append(f"Email {i+1}: Sender: \"{sender}\", Subject: \"{subject}\", Snippet: \"{snippet}\", Time/Date: \"{t_str}\"")
                
            inbox_text = "Gmail Inbox Data:\n" + "\n".join(email_items)
            
            ai_ans = ""
            if prompt:
                ai_ans = query_ai(ai_provider, prompt, page_context=inbox_text)
                
            browser.close()
            return {
                "type": "gmail",
                "status": "success",
                "sender": first_sender,
                "subject": first_subject,
                "snippet": first_snippet,
                "ai_response": ai_ans
            }
                
    except Exception as e:
        print(f"Error during automation: {e}")
        return {
            "type": "error",
            "status": "error",
            "message": str(e)
        }

if __name__ == '__main__':
    # Simple test placeholder
    print("Automation module ready.")
