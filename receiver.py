import threading
import json
import time
from http.server import HTTPServer, BaseHTTPRequestHandler

# In-memory storage for content received from Chrome extension
_content_store = {}
_content_events = {}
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
        if self.path == "/api/page_content":
            length = int(self.headers.get("Content-Length", 0))
            raw_data = self.rfile.read(length).decode("utf-8")
            try:
                data = json.loads(raw_data)
                task_id = str(data.get("taskId") or "default")
                content = data.get("content", "")
                with _lock:
                    _content_store[task_id] = content
                    if task_id in _content_events:
                        _content_events[task_id].set()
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

def start_receiver(port=54321):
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

def wait_for_page_content(task_id, timeout=12):
    """Wait for Chrome extension to send page content for the given task_id."""
    key = str(task_id or "default")
    evt = threading.Event()
    with _lock:
        if key in _content_store:
            return _content_store.pop(key)
        _content_events[key] = evt

    got = evt.wait(timeout)
    with _lock:
        _content_events.pop(key, None)
        return _content_store.pop(key, None) if got else None

