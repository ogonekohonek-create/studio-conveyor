import os
import re
import json
import time
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

DEFAULT_WORK_DIR = "/storage/emulated/0/StudioConveyor"
PORT = 8765

current_version_token = 1
active_tab_generation = 1
connected_tabs = {}
state_lock = threading.Lock()
app_instance = None

LIVE_RELOAD_SCRIPT = """
<script>
(function() {
    const urlParams = new URLSearchParams(window.location.search);
    const isKeepMode = urlParams.get('keep') === '1';
    const tabId = 'tab_' + Math.random().toString(36).substr(2, 9);
    let myGen = null, myToken = null;

    function tryCloseSelf() {
        try { window.open('', '_self', ''); window.close(); } catch (e) {}
        setTimeout(() => {
            document.title = 'Закрыто';
            document.body.innerHTML = '';
            window.location.replace('about:blank');
        }, 120);
    }

    async function checkState() {
        try {
            const res = await fetch('/__state?id=' + tabId + '&keep=' + (isKeepMode ? '1' : '0'));
            const data = await res.json();
            if (myGen === null) { myGen = data.gen; myToken = data.token; }
            else {
                if ((!isKeepMode && data.gen > myGen) || data.should_close) { tryCloseSelf(); return; }
                if (data.token !== myToken) { myToken = data.token; location.reload(); }
            }
        } catch (e) {}
    }
    checkState();
    setInterval(checkState, 400);
})();
</script>
"""

class LivePreviewHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/__state"):
            tab_id, is_keep = None, False
            if "?" in self.path:
                for p in self.path.split("?")[1].split("&"):
                    if p.startswith("id="): tab_id = p.split("=")[1]
                    elif p.startswith("keep="): is_keep = (p.split("=")[1] == "1")
            now = time.time()
            should_close = False
            with state_lock:
                for tid in [t for t, info in connected_tabs.items() if now - info["ts"] > 1.5]:
                    del connected_tabs[tid]
                if tab_id:
                    connected_tabs[tab_id] = {"ts": now, "keep": is_keep}
                    if not is_keep and len(connected_tabs) > 1:
                        newest_tid = max(connected_tabs.keys(), key=lambda k: connected_tabs[k]["ts"])
                        if tab_id != newest_tid:
                            should_close = True
                            del connected_tabs[tab_id]
                payload = json.dumps({"token": current_version_token, "gen": active_tab_generation, "should_close": should_close})
            self.send_response(200)
            self.send_header("Content-type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(payload.encode("utf-8"))
        elif self.path.startswith("/iter/"):
            num_part = self.path.split("/iter/")[1].split("?")[0]
            target_file = app_instance.site_manager.find_file_on_disk(int(num_part)) if (num_part.isdigit() and app_instance) else None
            self.send_response(200)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            if target_file and os.path.exists(target_file):
                with open(target_file, "r", encoding="utf-8") as f: html = f.read()
                self.wfile.write(self._inject_script(html).encode("utf-8"))
            else:
                self.wfile.write(f"<h1>Итерация {num_part} не найдена</h1>".encode("utf-8"))
        elif self.path == "/" or self.path.startswith("/index.html") or self.path.startswith("/?"):
            self.send_response(200)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            main_f = app_instance.main_file if app_instance else os.path.join(DEFAULT_WORK_DIR, "index.html")
            if os.path.exists(main_f):
                with open(main_f, "r", encoding="utf-8") as f: html = f.read()
                self.wfile.write(self._inject_script(html).encode("utf-8"))
            else:
                self.wfile.write(f"<h1>Файл index.html не найден: {main_f}</h1>".encode("utf-8"))
        else:
            base_d = app_instance.base_dir if app_instance else DEFAULT_WORK_DIR
            file_path = os.path.join(base_d, self.path.lstrip("/").split("?")[0])
            if os.path.isfile(file_path):
                self.send_response(200)
                self.end_headers()
                with open(file_path, "rb") as f: self.wfile.write(f.read())
            else:
                self.send_response(404)
                self.end_headers()

    def _inject_script(self, html):
        if "</body>" in html.lower():
            return re.sub(r"</body>", LIVE_RELOAD_SCRIPT + "\n</body>", html, count=1, flags=re.IGNORECASE)
        return html + LIVE_RELOAD_SCRIPT

    def log_message(self, format, *args):
        pass

def start_server():
    try:
        ThreadingHTTPServer.allow_reuse_address = True
        ThreadingHTTPServer(("127.0.0.1", PORT), LivePreviewHandler).serve_forever()
    except Exception:
        pass
