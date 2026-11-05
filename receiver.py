import threading
import json
import time
from http.server import HTTPServer, BaseHTTPRequestHandler

DEFAULT_PORT = 8765

# In-memory storage for content received from Chrome extension
_content_store = {}
_content_events = {}
_latest_content = None
_lock = threading.Lock()
_server_started = False

class BAutoReceiverHandler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self):
        global _latest_content
        if self.path == "/api/page_content":
            length = int(self.headers.get("Content-Length", 0))
            raw_data = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                data = json.loads(raw_data)
                task_id = str(data.get("taskId") or data.get("task_id") or "default")
                content = data.get("content", "")
                with _lock:
                    _latest_content = content
                    _content_store[task_id] = content
                    if task_id in _content_events:
                        _content_events[task_id].set()
                    # Also notify any generic waiters
                    if "any" in _content_events:
                        _content_events["any"].set()
            except Exception as e:
                print("Receiver parse error:", e)

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        # Silent logging to avoid console spam
        pass

def start_receiver(port=DEFAULT_PORT):
    global _server_started
    if _server_started:
        return
    _server_started = True
    def _run():
        try:
            server = HTTPServer(("127.0.0.1", port), BAutoReceiverHandler)
            server.serve_forever()
        except Exception as e:
            print(f"BAuto receiver could not bind on port {port}: {e}")
    t = threading.Thread(target=_run, daemon=True)
    t.start()

def wait_for_page_content(task_id, timeout=25):
    """
    Wait for Chrome extension to send page content for the given task_id
    (up to timeout seconds). Falls back to latest received content if key differs.
    """
    key = str(task_id or "default")
    evt = threading.Event()
    with _lock:
        if key in _content_store:
            return _content_store.pop(key)
        _content_events[key] = evt
        _content_events["any"] = evt

    got = evt.wait(timeout)
    with _lock:
        _content_events.pop(key, None)
        _content_events.pop("any", None)
        if key in _content_store:
            return _content_store.pop(key)
        if got and _latest_content:
            return _latest_content
        return None
