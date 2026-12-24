# СЕГМЕНТ 1 НАЧАЛО
# @ANCHOR:1.1 (code)
import os
import re
import sys
import ast
import json
import time
import threading
from datetime import date
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import flet as ft
import flet.canvas as cv

DEFAULT_WORK_DIR = "/storage/emulated/0/StudioConveyor"
PORT = 8765

current_version_token = 1
active_tab_generation = 1
connected_tabs = {}
state_lock = threading.Lock()
app_instance = None
# @/ANCHOR:1.1
# @ANCHOR:1.2 (code)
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
# @/ANCHOR:1.2
# @ANCHOR:1.3 (class LivePreviewHandler)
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
# @/ANCHOR:1.3
# @ANCHOR:1.4 (def start_server)
def start_server():
    try:
        ThreadingHTTPServer.allow_reuse_address = True
        ThreadingHTTPServer(("127.0.0.1", PORT), LivePreviewHandler).serve_forever()
    except Exception:
        pass
# @/ANCHOR:1.4
# СЕГМЕНТ 1 КОНЕЦ
# СЕГМЕНТ 1A НАЧАЛО
# @ANCHOR:1A.1 (class IterationManager)
class IterationManager:
    def __init__(self, root_dir, db_file, target_file, ext, start_num, flat_mode=False):
        self.root_dir, self.db_file, self.target_file, self.ext, self.start_num = root_dir, db_file, target_file, ext, start_num
        self.flat_mode = flat_mode
        self.nodes, self.active_num = {}, None
        self.load_and_sync()

    def parse_leading_number(self, filename):
        m = re.match(rf"^(\d+)(?:[\s\._].*)?{re.escape(self.ext)}$", filename, re.IGNORECASE)
        return int(m.group(1)) if m else None

    def get_hundred_folder(self, num):
        if self.flat_mode:
            os.makedirs(self.root_dir, exist_ok=True)
            return self.root_dir
        idx = ((num - 1) // 100) + 1 if self.start_num == 1 else max(1, num // 100)
        path = os.path.join(self.root_dir, str(idx))
        os.makedirs(path, exist_ok=True)
        return path

    def find_file_on_disk(self, num):
        if num is None:
            return None
        if self.flat_mode:
            if not os.path.isdir(self.root_dir):
                return None
            for fname in os.listdir(self.root_dir):
                if self.parse_leading_number(fname) == num:
                    return os.path.join(self.root_dir, fname)
            return None
        idx = ((num - 1) // 100) + 1 if self.start_num == 1 else max(1, num // 100)
        folder = os.path.join(self.root_dir, str(idx))
        if not os.path.isdir(folder):
            return None
        for fname in os.listdir(folder):
            if self.parse_leading_number(fname) == num:
                return os.path.join(folder, fname)
        return None

    def get_ancestor_chain(self, start_num, depth=4):
        chain, curr = [], str(start_num) if start_num is not None else None
        for _ in range(depth):
            if not curr or curr not in self.nodes:
                break
            chain.append(int(curr))
            curr = self.nodes[curr].get("parent")
        return chain

    def load_and_sync(self):
        try:
            os.makedirs(self.root_dir, exist_ok=True)
        except Exception:
            return
        if os.path.exists(self.db_file):
            try:
                with open(self.db_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.nodes, self.active_num = data.get("nodes", {}), data.get("active_num")
            except Exception:
                self.nodes = {}
        disk_files = {}
        if os.path.isdir(self.root_dir):
            if self.flat_mode:
                for fname in os.listdir(self.root_dir):
                    num = self.parse_leading_number(fname)
                    if num is not None:
                        disk_files[str(num)] = fname
            else:
                for sub in os.listdir(self.root_dir):
                    sub_path = os.path.join(self.root_dir, sub)
                    if os.path.isdir(sub_path) and sub.isdigit():
                        for fname in os.listdir(sub_path):
                            num = self.parse_leading_number(fname)
                            if num is not None:
                                disk_files[str(num)] = fname
        sorted_nums = sorted(int(k) for k in disk_files.keys())
        for idx, num_int in enumerate(sorted_nums):
            num_str = str(num_int)
            fname = disk_files[num_str]
            nm = re.match(rf"^\d+[\s_]+(.+){re.escape(self.ext)}$", fname, re.IGNORECASE)
            dnote = nm.group(1).strip() if nm else ""
            if dnote in ("studio", "backup") or re.match(r"^studio_v\d+$", dnote):
                dnote = ""
            auto_parent = str(sorted_nums[idx - 1]) if idx > 0 else None
            if num_str not in self.nodes:
                self.nodes[num_str] = {"parent": auto_parent, "note": dnote, "filename": fname}
            else:
                self.nodes[num_str]["filename"] = fname
                if dnote:
                    self.nodes[num_str]["note"] = dnote
                if self.flat_mode and idx > 0 and not self.nodes[num_str].get("parent"):
                    self.nodes[num_str]["parent"] = auto_parent
        for num_str in list(self.nodes.keys()):
            if num_str not in disk_files:
                del self.nodes[num_str]
        if not self.nodes and os.path.exists(self.target_file):
            with open(self.target_file, "r", encoding="utf-8") as f:
                content = f.read()
            self.create_iteration(content, parent=None, note="базовая", write_target=False)
        elif self.nodes and (not self.active_num or str(self.active_num) not in self.nodes):
            self.active_num = max(int(k) for k in self.nodes.keys())
        self.save_db()

    def save_db(self):
        try:
            with open(self.db_file, "w", encoding="utf-8") as f:
                json.dump({"active_num": self.active_num, "nodes": self.nodes}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def get_next_number(self):
        return self.start_num if not self.nodes else max(int(k) for k in self.nodes.keys()) + 1

    def create_iteration(self, content, parent=None, note="", write_target=True):
        num = self.get_next_number()
        folder = self.get_hundred_folder(num)
        cnote = re.sub(r'[\\/:*?"<>|]', "", note).strip()
        fname = f"{num} {cnote}{self.ext}" if cnote else f"{num}{self.ext}"
        with open(os.path.join(folder, fname), "w", encoding="utf-8") as f:
            f.write(content)
        if write_target:
            os.makedirs(os.path.dirname(self.target_file), exist_ok=True)
            with open(self.target_file, "w", encoding="utf-8") as f:
                f.write(content)
        self.nodes[str(num)] = {"parent": str(parent) if parent is not None else None, "note": cnote, "filename": fname}
        self.active_num = num
        self.save_db()
        return num

    def checkout_iteration(self, num):
        path = self.find_file_on_disk(num)
        if not path:
            return False
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        with open(self.target_file, "w", encoding="utf-8") as f:
            f.write(content)
        self.active_num = num
        self.save_db()
        return True

    def rename_note(self, num, new_note):
        old_path = self.find_file_on_disk(num)
        if not old_path:
            return False
        cnote = re.sub(r'[\\/:*?"<>|]', "", new_note).strip()
        new_fname = f"{num} {cnote}{self.ext}" if cnote else f"{num}{self.ext}"
        os.rename(old_path, os.path.join(os.path.dirname(old_path), new_fname))
        self.nodes[str(num)]["note"], self.nodes[str(num)]["filename"] = cnote, new_fname
        self.save_db()
        return True
# @/ANCHOR:1A.1
# СЕГМЕНТ 1A КОНЕЦ
# СЕГМЕНТ 2A НАЧАЛО
# @ANCHOR:2A.1 (code)
STUDIO_SEG_PATTERN = re.compile(
    r"#\s*СЕГМЕНТ\s+([A-Za-zА-Яа-я0-9_-]+)\s+НАЧАЛО.*?#\s*СЕГМЕНТ\s+\1\s+КОНЕЦ",
    re.DOTALL | re.IGNORECASE
)
HTML_SEG_PATTERN = re.compile(
    r"(<!--\s*СЕГМЕНТ\s+([A-Za-zА-Яа-я0-9_-]+)\s+НАЧАЛО\s*-->)(.*?)(<!--\s*СЕГМЕНТ\s+\2\s+КОНЕЦ\s*-->)",
    re.DOTALL | re.IGNORECASE
)
SECTION_HEADER_PATTERN = re.compile(
    r"\[(SITE|SERVER|STUDIO)\][ \t]*([^\r\n<]*)",
    re.IGNORECASE
)
DIFF_PAIR_PATTERN = re.compile(
    r"<<<<<<<\s*БЫЛО\s*\r?\n(.*?)\r?\n=======\s*\r?\n(.*?)\r?\n>>>>>>>\s*СТАЛО",
    re.DOTALL
)
ANCHOR_PASTE_PATTERN = re.compile(
    r"(?:<!--\s*|/\*\s*|#\s*|//\s*)?@ANCHOR:([A-Za-z0-9]{16})[^\r\n]*\r?\n(.*?)(?:<!--\s*|/\*\s*|#\s*|//\s*)?@/ANCHOR:\1[^\r\n]*",
    re.DOTALL
)
ANCHOR_ID_RX = r"(?:[A-Za-z0-9]{16}|[0-9]+[A-Za-zА-Яа-я]?\.[0-9]+[a-zа-я0-9]*)"
ANCHOR_OP_PATTERN = re.compile(
    rf"^[ \t]*(?:<!--\s*|/\*\s*|#\s*|//\s*)?@ANCHOR:({ANCHOR_ID_RX})[^\r\n]*?"
    rf"(?:-->|\*/)?[ \t]*(?:(-->|\+)\s*(?:<!--\s*|/\*\s*|#\s*|//\s*)?@ANCHOR:({ANCHOR_ID_RX})[^\r\n]*|(delete|del|удалить)\b[^\r\n]*)",
    re.IGNORECASE | re.MULTILINE
)
# @/ANCHOR:2A.1
# @ANCHOR:2A.2 (def normalize_code)
def normalize_code(text):
    if not text:
        return ""
    return "\n".join(line.rstrip() for line in text.strip().splitlines())
# @/ANCHOR:2A.2
# @ANCHOR:2A.3 (def _strip_seg_wrappers)
def _strip_seg_wrappers(block_text):
    lines = block_text.strip().splitlines()
    if lines and re.match(r"^\s*(?:<!--\s*|#\s*)СЕГМЕНТ\s+[A-Za-zА-Яа-я0-9_-]+\s+НАЧАЛО", next(iter(lines)), re.IGNORECASE):
        lines = lines[1:]
    if lines and re.match(r"^\s*(?:<!--\s*|#\s*)СЕГМЕНТ\s+[A-Za-zА-Яа-я0-9_-]+\s+КОНЕЦ", lines[-1], re.IGNORECASE):
        lines = lines[:-1]
    return "\n".join(line.rstrip() for line in lines).strip("\r\n")
# @/ANCHOR:2A.3
# @ANCHOR:2A.4 (def _align_python_segment_indent)
def _align_python_segment_indent(old_body, new_body):
    old_lines = [l.replace("\t", "    ") for l in old_body.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    new_lines = [l.replace("\t", "    ") for l in new_body.splitlines()]
    non_empty_new = [l for l in new_lines if l.strip() and not l.lstrip().startswith("#")]
    if not old_lines or not non_empty_new:
        return new_body
    target_indent = min(len(l) - len(l.lstrip(" ")) for l in old_lines)
    current_indent = min(len(l) - len(l.lstrip(" ")) for l in non_empty_new)
    shift = target_indent - current_indent
    if shift == 0:
        return new_body
    return "\n".join(
        "" if not l.strip() else (" " * max(0, (len(l) - len(l.lstrip(" "))) + shift)) + l.lstrip(" ")
        for l in new_lines
    )
# @/ANCHOR:2A.4
# @ANCHOR:2A.5 (def _flatten_with_map)
def _flatten_with_map(text):
    flat_chars, idx_map, in_space = [], [], False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not in_space and flat_chars:
                flat_chars.append(" ")
                idx_map.append(i)
                in_space = True
        else:
            flat_chars.append(ch)
            idx_map.append(i)
            in_space = False
    if flat_chars and flat_chars[-1] == " ":
        flat_chars.pop()
        idx_map.pop()
    return "".join(flat_chars), idx_map
# @/ANCHOR:2A.5
# @ANCHOR:2A.6 (def smart_replace_in_text)
def smart_replace_in_text(target_text, old_snippet, new_snippet):
    if not old_snippet.strip():
        return target_text, "Пустой блок БЫЛО"
    count_exact = target_text.count(old_snippet)
    if count_exact == 1:
        return target_text.replace(old_snippet, new_snippet, 1), None
    if count_exact > 1:
        return target_text, "Найдено несколько одинаковых мест БЫЛО"
    target_lines = target_text.splitlines(keepends=True)
    old_lines = [l.strip() for l in old_snippet.splitlines() if l.strip()]
    non_empty_indices = [i for i, l in enumerate(target_lines) if l.strip()]
    n = len(old_lines)
    match_spans = []
    for idx in range(len(non_empty_indices) - n + 1):
        window = [target_lines[non_empty_indices[idx + k]].strip() for k in range(n)]
        if window == old_lines:
            match_spans.append((non_empty_indices[idx], non_empty_indices[idx + n - 1]))
    if len(match_spans) == 1:
        s_line, e_line = next(iter(match_spans))
        new_lines = new_snippet.splitlines(keepends=True)
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines[-1] += "\n"
        return "".join(target_lines[:s_line]) + "".join(new_lines) + "".join(target_lines[e_line + 1:]), None
    flat_target, idx_map = _flatten_with_map(target_text)
    flat_old, _ = _flatten_with_map(old_snippet)
    if flat_old and flat_target.count(flat_old) == 1:
        pos = flat_target.find(flat_old)
        orig_start = idx_map[pos]
        orig_end = idx_map[pos + len(flat_old) - 1] + 1
        while orig_end < len(target_text) and target_text[orig_end] in " \t":
            orig_end += 1
        return target_text[:orig_start] + new_snippet + target_text[orig_end:], None
    flat_new, _ = _flatten_with_map(new_snippet)
    if flat_new and flat_new in flat_target:
        return target_text, None
    return target_text, "Не найден фрагмент БЫЛО"
# @/ANCHOR:2A.6
# СЕГМЕНТ 2A КОНЕЦ
# СЕГМЕНТ 2B НАЧАЛО
# @ANCHOR:2B.1 (code)
_CYR_TO_LAT = {
    "А": "A", "Б": "B", "В": "C", "Г": "G", "Д": "D", "Е": "E",
    "Ё": "E", "Ж": "J", "З": "Z", "И": "I", "Й": "I", "К": "K",
    "Л": "L", "М": "M", "Н": "N", "О": "O", "П": "P", "Р": "R",
    "С": "C", "Т": "T", "У": "U", "Ф": "F", "Х": "H", "Ц": "C",
    "Ч": "H", "Ш": "S", "Щ": "S", "Ъ": "X", "Ы": "Y", "Ь": "X",
    "Э": "E", "Ю": "U", "Я": "Y"
}
_ENG_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# @/ANCHOR:2B.1
# @ANCHOR:2B.2 (def _letter_rank)
def _letter_rank(ch):
    c = ch.upper()
    return (0, _ENG_ALPHABET.index(c)) if c in _ENG_ALPHABET else (1, ord(c))
# @/ANCHOR:2B.2
# @ANCHOR:2B.3 (def _norm_seg_id)
def _norm_seg_id(seg_id):
    if isinstance(seg_id, (tuple, list)):
        seg_id = next(iter(seg_id), "")
    up = str(seg_id or "").strip().upper()
    out = [
        _CYR_TO_LAT.get(ch, ch)
        for ch in up
        if ch not in ("-", "_")
    ]
    return re.sub(r"^0+(\d)", r"\1", "".join(out))
# @/ANCHOR:2B.3
# @ANCHOR:2B.4 (def _seg_sort_key)
def _seg_sort_key(seg_id):
    nid = _norm_seg_id(seg_id)
    tokens = re.findall(r"\d+|[A-Z]+|[^0-9A-Z]+", nid)
    key = []
    for tok in tokens:
        if tok.isdigit():
            key.append((0, int(tok), ()))
        elif tok.isalpha():
            key.append((1, 0, tuple(_letter_rank(c) for c in tok)))
        else:
            key.append((2, 0, (tok,)))
    return tuple(key)
# @/ANCHOR:2B.4
# @ANCHOR:2B.5 (def _is_delete_marker)
def _is_delete_marker(body_text):
    cleaned = re.sub(r"<!--.*?-->|/\*.*?\*/|#[^\r\n]*|//[^\r\n]*", "", body_text or "", flags=re.DOTALL).strip()
    return cleaned.upper() in ("DELETE", "DEL", "УДАЛИТЬ", "DROP", "NONE")
# @/ANCHOR:2B.5
# @ANCHOR:2B.6 (def _is_seg_prefix)
def _is_seg_prefix(parent_id, child_id):
    if len(parent_id) >= len(child_id) or not child_id.startswith(parent_id):
        return False
    p_last = parent_id[-1]
    c_next = child_id[len(parent_id)]
    return (p_last.isdigit() and c_next.isalpha()) or (p_last.isalpha() and c_next.isdigit())
# @/ANCHOR:2B.6
# @ANCHOR:2B.7 (def normalize_anchor_id)
def normalize_anchor_id(aid):
    s = str(aid or "").strip()
    if "." in s:
        left, right = s.split(".", 1)
        return f"{left.upper()}.{right.lower()}"
    return s
# @/ANCHOR:2B.7
# @ANCHOR:2B.8 (def _detect_html_anchor_ctx)
def _detect_html_anchor_ctx(html_text, pos):
    prefix = html_text[:pos].lower()
    if prefix.rfind("<script") > prefix.rfind("</script>"):
        return "script"
    if prefix.rfind("<style") > prefix.rfind("</style>"):
        return "style"
    return "html"
# @/ANCHOR:2B.8
# @ANCHOR:2B.9 (def _format_anchor_bounds)
def _format_anchor_bounds(aid, ctx, label=""):
    lbl = f" ({label})" if label else ""
    if ctx == "script":
        return f"// @ANCHOR:{aid}{lbl}", f"// @/ANCHOR:{aid}"
    if ctx == "style":
        return f"/* @ANCHOR:{aid}{lbl} */", f"/* @/ANCHOR:{aid} */"
    if ctx == "py":
        return f"# @ANCHOR:{aid}{lbl}", f"# @/ANCHOR:{aid}"
    return f"<!-- @ANCHOR:{aid}{lbl} -->", f"<!-- @/ANCHOR:{aid} -->"
# @/ANCHOR:2B.9
# СЕГМЕНТ 2B КОНЕЦ
# СЕГМЕНТ 2C НАЧАЛО
# @ANCHOR:2C.1 (def _make_html_anchor_tag)
def _make_html_anchor_tag(aid, is_close, ctx, label=""):
    prefix = "@/ANCHOR:" if is_close else "@ANCHOR:"
    lbl = f" ({label})" if (label and not is_close) else ""
    if ctx == "script":
        return f"// {prefix}{aid}{lbl}\n"
    if ctx == "style":
        return f"/* {prefix}{aid}{lbl} */\n"
    return f"<!-- {prefix}{aid}{lbl} -->\n"
# @/ANCHOR:2C.1
# @ANCHOR:2C.2 (def _is_safe_split_line)
def _is_safe_split_line(line_str, ctx):
    s = line_str.strip()
    if not s:
        return True
    if ctx == "html":
        return any(s.endswith(t) for t in ("</details>", "</div>", "</section>", "</header>", "</footer>", "</script>", "</style>"))
    return s in ("}", "};", ");") or s.endswith("}")
# @/ANCHOR:2C.2
# @ANCHOR:2C.3 (def _rechunk_html_segment_body)
def _rechunk_html_segment_body(body_text, seg_id, used_ids, chunk_lines=50, base_ctx="html"):
    chunk_lines = max(5, min(500, int(chunk_lines or 50)))
    seg_prefix = _norm_seg_id(seg_id) or "1"
    clean_text = re.sub(r"[ \t]*(?:<!--\s*|/\*\s*|//\s*)?@/?\s*ANCHOR:[^\r\n]*\r?\n?", "", body_text).strip("\r\n")
    if not clean_text.strip():
        return "", 0
    lines = clean_text.splitlines(keepends=True)
    out, created, sub_idx, cur_ctx = [], 0, 1, base_ctx
    i, n = 0, len(lines)
    while i < n:
        ln = lines[i]
        low = ln.lower()
        if not ln.strip():
            out.append(ln)
            i += 1
            continue
        has_sc_open, has_sc_close = bool(re.search(r"<script\b", low)), bool(re.search(r"</script\s*>", low))
        has_st_open, has_st_close = bool(re.search(r"<style\b", low)), bool(re.search(r"</style\s*>", low))
        if has_sc_open and not has_sc_close:
            out.append(ln if ln.endswith("\n") else ln + "\n")
            cur_ctx = "script"
            i += 1
            continue
        if has_sc_close and not has_sc_open:
            out.append(ln if ln.endswith("\n") else ln + "\n")
            cur_ctx = "html"
            i += 1
            continue
        if has_st_open and not has_st_close:
            out.append(ln if ln.endswith("\n") else ln + "\n")
            cur_ctx = "style"
            i += 1
            continue
        if has_st_close and not has_st_open:
            out.append(ln if ln.endswith("\n") else ln + "\n")
            cur_ctx = "html"
            i += 1
            continue
        z_ctx, chunk = cur_ctx, []
        while i < n:
            cur_ln = lines[i]
            cur_low = cur_ln.lower()
            if (re.search(r"</?script\b", cur_low) or re.search(r"</?style\b", cur_low)) and not (
                (re.search(r"<script\b", cur_low) and re.search(r"</script\s*>", cur_low)) or
                (re.search(r"<style\b", cur_low) and re.search(r"</style\s*>", cur_low))
            ):
                break
            chunk.append(cur_ln)
            i += 1
            if z_ctx != "style" and len(chunk) >= chunk_lines:
                if _is_safe_split_line(chunk[-1], z_ctx) or len(chunk) >= chunk_lines + 25:
                    break
        while chunk and not chunk[-1].strip():
            chunk.pop()
        if not chunk:
            continue
        cid = f"{seg_prefix}.{sub_idx}"
        sub_idx += 1
        used_ids.add(cid)
        out.append(_make_html_anchor_tag(cid, False, z_ctx))
        out.extend(chunk)
        if not out[-1].endswith("\n"):
            out[-1] += "\n"
        out.append(_make_html_anchor_tag(cid, True, z_ctx))
        created += 1
    return "".join(out).rstrip("\n") + "\n", created
# @/ANCHOR:2C.3
# @ANCHOR:2C.4 (def build_anchored_html_text)
def build_anchored_html_text(html_text, chunk_lines=50):
    if not HTML_SEG_PATTERN.search(html_text):
        stripped = html_text.strip()
        if not stripped:
            return html_text, 0
        html_text = f"<!-- СЕГМЕНТ 1 НАЧАЛО -->\n{stripped}\n<!-- СЕГМЕНТ 1 КОНЕЦ -->\n"
    used_ids, total_created = set(), 0
    def add_html_anchor(m):
        nonlocal total_created
        head, seg_id, body, foot = m.group(1), m.group(2), m.group(3), m.group(4)
        base_ctx = _detect_html_anchor_ctx(html_text, m.start())
        new_body, cnt = _rechunk_html_segment_body(body, seg_id, used_ids, chunk_lines=chunk_lines, base_ctx=base_ctx)
        total_created += cnt
        return f"{head}\n{new_body}{foot}"
    return HTML_SEG_PATTERN.sub(add_html_anchor, html_text), total_created
# @/ANCHOR:2C.4
# @ANCHOR:2C.5 (def validate_html_scripts)
def validate_html_scripts(html_text):
    if not html_text:
        return None
    opens = len(re.findall(r"<script\b[^>]*>", html_text, re.IGNORECASE))
    closes = len(re.findall(r"</script\s*>", html_text, re.IGNORECASE))
    if opens != closes:
        return f"Нарушен баланс тегов <script>: открыто {opens}, закрыто {closes}"
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script\s*>", html_text, re.DOTALL | re.IGNORECASE)
    for idx, sc in enumerate(scripts, 1):
        if sc.strip() and re.search(r"<!--\s*@/?ANCHOR:", sc):
            return f"HTML-комментарий якоря внутри <script> #{idx}"
    return None
# @/ANCHOR:2C.5
# СЕГМЕНТ 2C КОНЕЦ
# СЕГМЕНТ 2D НАЧАЛО
# @ANCHOR:2D.1 (def parse_anchor_commands)
def parse_anchor_commands(raw_pasted):
    cmds, seen_spans = [], []
    def _overlaps(s, e):
        return any(not (e <= a or s >= b) for a, b in seen_spans)
    for m in ANCHOR_OP_PATTERN.finditer(raw_pasted):
        raw_new_id, op_sym, raw_ref_id, del_word = m.group(1), m.group(2), m.group(3), m.group(4)
        new_id = normalize_anchor_id(raw_new_id)
        ref_id = normalize_anchor_id(raw_ref_id) if raw_ref_id else new_id
        start_pos = m.start()
        if del_word:
            cmds.append({"op": "delete", "new_id": new_id, "ref_id": new_id, "body": "", "span": (start_pos, m.end())})
            seen_spans.append((start_pos, m.end()))
            continue
        close_rx = re.compile(rf"^[ \t]*(?:<!--\s*|/\*\s*|#\s*|//\s*)?@/ANCHOR:{re.escape(raw_new_id)}[^\r\n]*", re.IGNORECASE | re.MULTILINE)
        cm = close_rx.search(raw_pasted, m.end())
        if not cm:
            continue
        body_start = m.end()
        if body_start < len(raw_pasted) and raw_pasted[body_start] == "\r":
            body_start += 1
        if body_start < len(raw_pasted) and raw_pasted[body_start] == "\n":
            body_start += 1
        body = raw_pasted[body_start:cm.start()]
        if DIFF_PAIR_PATTERN.search(body) or SECTION_HEADER_PATTERN.search(body):
            continue
        op_type = "insert_after" if op_sym == "+" else "replace"
        cmds.append({"op": op_type, "new_id": new_id, "ref_id": ref_id, "body": body, "span": (start_pos, cm.end())})
        seen_spans.append((start_pos, cm.end()))
    for m in ANCHOR_PASTE_PATTERN.finditer(raw_pasted):
        if _overlaps(m.start(), m.end()):
            continue
        aid, new_body = normalize_anchor_id(m.group(1)), m.group(2)
        if DIFF_PAIR_PATTERN.search(new_body) or SECTION_HEADER_PATTERN.search(new_body):
            continue
        op_type = "delete" if _is_delete_marker(new_body) else "replace"
        cmds.append({"op": op_type, "new_id": aid, "ref_id": aid, "body": "" if op_type == "delete" else new_body, "span": (m.start(), m.end())})
        seen_spans.append((m.start(), m.end()))
    cmds.sort(key=lambda c: c["span"][0])
    return cmds
# @/ANCHOR:2D.1
# @ANCHOR:2D.2 (def _anchor_sort_key)
def _anchor_sort_key(aid):
    s = normalize_anchor_id(aid)
    if "." in s:
        left, right = s.split(".", 1)
        return (0, _seg_sort_key(left), _seg_sort_key(right))
    return (1, _seg_sort_key(s), ())
# @/ANCHOR:2D.2
# @ANCHOR:2D.3 (def _topo_sort_anchor_cmds)
def _topo_sort_anchor_cmds(cmds, existing_ids):
    available, pending, ordered = set(existing_ids), list(cmds), []
    while pending:
        progressed, next_pending = False, []
        for c in pending:
            if c["ref_id"] in available:
                ordered.append(c)
                if c["op"] == "delete":
                    available.discard(c["ref_id"])
                else:
                    if c["op"] == "replace" and c["new_id"] != c["ref_id"]:
                        available.discard(c["ref_id"])
                    available.add(c["new_id"])
                progressed = True
            else:
                next_pending.append(c)
        if not progressed:
            break
        pending = next_pending
    return ordered, pending
# @/ANCHOR:2D.3
# @ANCHOR:2D.4 (def _auto_sort_named_anchors_in_text)
def _auto_sort_named_anchors_in_text(text, is_html=True):
    if not text:
        return text
    seg_rx = HTML_SEG_PATTERN if is_html else STUDIO_SEG_PATTERN
    block_rx = re.compile(rf"([ \t]*(?:<!--\s*|/\*\s*|#\s*|//\s*)?@ANCHOR:({ANCHOR_ID_RX})[^\r\n]*\r?\n.*?[ \t]*(?:<!--\s*|/\*\s*|#\s*|//\s*)?@/ANCHOR:\2[^\r\n]*)", re.DOTALL | re.IGNORECASE)
    def _sort_body(body):
        matches = list(block_rx.finditer(body))
        if len(matches) < 2:
            return body
        named_indices = [idx for idx, m in enumerate(matches) if "." in m.group(2)]
        if len(named_indices) < 2:
            return body
        first_ctx = matches[next(iter(named_indices))].group(1).lstrip()[:2]
        if any(matches[idx].group(1).lstrip()[:2] != first_ctx for idx in named_indices):
            return body
        between_texts = [body[matches[named_indices[k]].end():matches[named_indices[k + 1]].start()] for k in range(len(named_indices) - 1)]
        if any(re.search(r"</?(?:script|style)\b", bt, re.IGNORECASE) for bt in between_texts):
            return body
        sorted_blocks = [matches[idx].group(1) for idx in sorted(named_indices, key=lambda idx: _anchor_sort_key(matches[idx].group(2)))]
        out, last_pos = [], 0
        for pos_i, orig_idx in enumerate(named_indices):
            m = matches[orig_idx]
            out.append(body[last_pos:m.start()])
            out.append(sorted_blocks[pos_i])
            last_pos = m.end()
        out.append(body[last_pos:])
        return "".join(out)
    if seg_rx.search(text):
        if is_html:
            return seg_rx.sub(lambda m: f"{m.group(1)}{_sort_body(m.group(3))}{m.group(4)}", text)
        def _sub_py(m):
            lines = m.group(0).splitlines(keepends=True)
            return f"{next(iter(lines))}{_sort_body(''.join(lines[1:-1]))}{lines[-1]}"
        return seg_rx.sub(_sub_py, text)
    return _sort_body(text)
# @/ANCHOR:2D.4
# @ANCHOR:2D.5 (def _format_missing_anchor_hint)
def _format_missing_anchor_hint(ref_id, existing_ids):
    if "." in ref_id:
        prefix = ref_id.split(".", 1)[0] + "."
        neighbors = sorted([x for x in existing_ids if x.startswith(prefix)], key=_anchor_sort_key)
        if neighbors:
            return f"Не найден @ANCHOR:{ref_id} (доступны: {', '.join(neighbors[:8])})"
    return f"Не найден @ANCHOR:{ref_id}"
# @/ANCHOR:2D.5
# СЕГМЕНТ 2D КОНЕЦ
# СЕГМЕНТ 2E НАЧАЛО
# @ANCHOR:2E.1 (def _apply_anchor_cmds_to_target)
def _apply_anchor_cmds_to_target(target_text, cmds, is_html=True):
    if not target_text or not cmds:
        return target_text, [], []
    existing_ids = {normalize_anchor_id(x) for x in re.findall(rf"@ANCHOR:({ANCHOR_ID_RX})", target_text)}
    ordered, unresolved = _topo_sort_anchor_cmds(cmds, existing_ids)
    updated, hits, errors = target_text, [], []
    for c in ordered:
        op, new_id, ref_id, body = c["op"], c["new_id"], c["ref_id"], c["body"]
        if is_html:
            block_rx = re.compile(rf"^([ \t]*)(?:<!--\s*|/\*\s*|#\s*|//\s*)?@ANCHOR:{re.escape(ref_id)}([^\r\n]*?)\r?\n(.*?)([ \t]*)(?:<!--\s*|/\*\s*|#\s*|//\s*)?@/ANCHOR:{re.escape(ref_id)}[^\r\n]*", re.DOTALL | re.MULTILINE | re.IGNORECASE)
        else:
            block_rx = re.compile(rf"^([ \t]*)#\s*@ANCHOR:{re.escape(ref_id)}([^\r\n]*?)\r?\n(.*?)([ \t]*)#\s*@/ANCHOR:{re.escape(ref_id)}[^\r\n]*", re.DOTALL | re.MULTILINE | re.IGNORECASE)
        m = block_rx.search(updated)
        if not m:
            errors.append(_format_missing_anchor_hint(ref_id, existing_ids))
            continue
        lead_indent, old_tail, old_body = m.group(1), m.group(2), m.group(3)
        lbl_m = re.search(r"\(([^)]+)\)", old_tail)
        old_label = lbl_m.group(1) if lbl_m else ""
        if op == "delete":
            del_rx = re.compile(rf"\r?\n?{block_rx.pattern}[ \t]*\r?\n?", re.DOTALL | re.MULTILINE | re.IGNORECASE)
            updated = del_rx.sub("\n", updated, count=1)
            hits.append(f"-Якорь {ref_id}")
            continue
        ctx = _detect_html_anchor_ctx(updated, m.start()) if is_html else "py"
        clean_body = body if is_html else _align_python_segment_indent(old_body, body)
        if clean_body and not clean_body.endswith("\n"):
            clean_body += "\n"
        open_tag, close_tag = _format_anchor_bounds(new_id, ctx, old_label if op == "replace" else "")
        new_block = f"{lead_indent}{open_tag}\n{clean_body}{lead_indent}{close_tag}"
        if op == "replace":
            updated = block_rx.sub(lambda _: new_block, updated, count=1)
            hits.append(f"Якорь {ref_id}→{new_id}" if new_id != ref_id else f"Якорь {new_id}")
        elif op == "insert_after":
            updated = block_rx.sub(lambda mm: f"{mm.group(0)}\n{new_block}", updated, count=1)
            hits.append(f"+Якорь {new_id}")
    for u in unresolved:
        errors.append(_format_missing_anchor_hint(u["ref_id"], existing_ids))
    if not errors and hits:
        updated = _auto_sort_named_anchors_in_text(updated, is_html=is_html)
    return updated, hits, errors
# @/ANCHOR:2E.1
# @ANCHOR:2E.2 (def apply_anchors_automatically)
def apply_anchors_automatically(html_text, py_text, raw_pasted, studio_text=""):
    cmds = parse_anchor_commands(raw_pasted)
    if not cmds:
        return html_text, py_text, studio_text, [], [], [], []
    html_ids = {normalize_anchor_id(x) for x in re.findall(rf"@ANCHOR:({ANCHOR_ID_RX})", html_text or "")}
    py_ids = {normalize_anchor_id(x) for x in re.findall(rf"@ANCHOR:({ANCHOR_ID_RX})", py_text or "")}
    st_ids = {normalize_anchor_id(x) for x in re.findall(rf"@ANCHOR:({ANCHOR_ID_RX})", studio_text or "")}
    html_cmds, py_cmds, st_cmds, orphan_cmds = [], [], [], []
    pending = list(cmds)
    while pending:
        progressed, nxt = False, []
        for c in pending:
            rid, nid = c["ref_id"], c["new_id"]
            if rid in html_ids:
                html_cmds.append(c)
                html_ids.discard(rid) if c["op"] == "delete" else (html_ids.discard(rid) if (c["op"] == "replace" and nid != rid) else None, html_ids.add(nid))
                progressed = True
            elif rid in py_ids:
                py_cmds.append(c)
                py_ids.discard(rid) if c["op"] == "delete" else (py_ids.discard(rid) if (c["op"] == "replace" and nid != rid) else None, py_ids.add(nid))
                progressed = True
            elif rid in st_ids:
                st_cmds.append(c)
                st_ids.discard(rid) if c["op"] == "delete" else (st_ids.discard(rid) if (c["op"] == "replace" and nid != rid) else None, st_ids.add(nid))
                progressed = True
            else:
                nxt.append(c)
        if not progressed:
            orphan_cmds = nxt
            break
        pending = nxt
    all_ids = html_ids | py_ids | st_ids
    all_errors = [_format_missing_anchor_hint(c["ref_id"], all_ids) for c in orphan_cmds]
    updated_html, site_hits, h_errs = _apply_anchor_cmds_to_target(html_text, html_cmds, is_html=True)
    updated_py, srv_hits, p_errs = _apply_anchor_cmds_to_target(py_text, py_cmds, is_html=False)
    updated_st, st_hits, s_errs = _apply_anchor_cmds_to_target(studio_text, st_cmds, is_html=False)
    all_errors.extend(h_errs + p_errs + s_errs)
    return updated_html, updated_py, updated_st, site_hits, srv_hits, st_hits, all_errors
# @/ANCHOR:2E.2
# СЕГМЕНТ 2E КОНЕЦ
# СЕГМЕНТ 2F НАЧАЛО
# @ANCHOR:2F.1 (def _apply_structural_segment_merge)
def _apply_structural_segment_merge(text, incoming_items, is_html=True):
    make_head = (lambda sid: f"<!-- СЕГМЕНТ {sid} НАЧАЛО -->") if is_html else (lambda sid: f"# СЕГМЕНТ {sid} НАЧАЛО")
    make_foot = (lambda sid: f"<!-- СЕГМЕНТ {sid} КОНЕЦ -->") if is_html else (lambda sid: f"# СЕГМЕНТ {sid} КОНЕЦ")
    incoming_clean, seen_bodies, to_delete = {}, set(), set()
    for raw_id, full_block in incoming_items:
        nid = _norm_seg_id(raw_id)
        body_norm = _strip_seg_wrappers(full_block)
        if _is_delete_marker(body_norm):
            to_delete.add(nid)
            continue
        if not body_norm or body_norm in seen_bodies or nid in incoming_clean:
            continue
        seen_bodies.add(body_norm)
        incoming_clean[nid] = body_norm
    if not incoming_clean and not to_delete:
        return text, []
    rx = HTML_SEG_PATTERN if is_html else STUDIO_SEG_PATTERN
    matches = list(rx.finditer(text))
    catalog = {}
    first_start = next(iter(matches)).start() if matches else None
    last_end = matches[-1].end() if matches else None
    for m in matches:
        sid = _norm_seg_id(m.group(2) if is_html else m.group(1))
        catalog[sid] = _strip_seg_wrappers(m.group(0))
    applied_ids = []
    for nid in sorted(to_delete, key=_seg_sort_key):
        if nid in catalog:
            del catalog[nid]
            applied_ids.append(f"-{nid}")
    for nid in sorted(incoming_clean.keys(), key=_seg_sort_key):
        body_norm = incoming_clean[nid]
        if nid in catalog and not is_html:
            body_norm = _align_python_segment_indent(catalog[nid], body_norm)
        old_kids = sorted([k for k in catalog if _is_seg_prefix(nid, k)], key=_seg_sort_key)
        for k in old_kids:
            del catalog[k]
        old_parents = [k for k in catalog if _is_seg_prefix(k, nid)]
        for p in old_parents:
            del catalog[p]
        catalog[nid] = body_norm
        applied_ids.append(f"{'+'.join(old_kids)}→{nid}" if old_kids else nid)
    if not catalog:
        if first_start is not None and last_end is not None:
            parts = [p for p in (text[:first_start].rstrip(), text[last_end:].lstrip()) if p]
            return ("\n\n".join(parts) + "\n") if parts else "", applied_ids
        return text, applied_ids
    sorted_blocks = [f"{make_head(k)}\n{catalog[k]}\n{make_foot(k)}" for k in sorted(catalog.keys(), key=_seg_sort_key)]
    joined_catalog = "\n\n".join(sorted_blocks)
    if first_start is not None and last_end is not None:
        parts = [p for p in (text[:first_start].rstrip(), joined_catalog, text[last_end:].lstrip()) if p]
        updated = "\n\n".join(parts) + "\n"
    else:
        if is_html and "</body>" in text.lower():
            updated = re.sub(r"</body>", lambda _: "\n" + joined_catalog + "\n</body>", text, count=1, flags=re.IGNORECASE)
        else:
            updated = text.rstrip() + "\n\n" + joined_catalog + "\n"
    return updated, applied_ids
# @/ANCHOR:2F.1
# @ANCHOR:2F.2 (def resolve_duplicate_html_segments)
def resolve_duplicate_html_segments(pasted_text, manager):
    cleaned = re.sub(r"<!--\s*/?\s*СЕГМЕНТ\s+[A-Za-zА-Яа-я0-9_-]+\s+ПАТЧ\s*-->", "", pasted_text, flags=re.IGNORECASE)
    matches = list(HTML_SEG_PATTERN.finditer(cleaned))
    if not matches:
        return []
    grouped, seen_bodies = {}, set()
    for m in matches:
        full_block = m.group(0)
        body_norm = _strip_seg_wrappers(full_block)
        if _is_delete_marker(body_norm):
            grouped[_norm_seg_id(m.group(2))] = [full_block]
            continue
        if body_norm in seen_bodies:
            continue
        seen_bodies.add(body_norm)
        grouped.setdefault(_norm_seg_id(m.group(2)), []).append(full_block)
    recent_htmls = []
    for num in manager.get_ancestor_chain(manager.active_num, depth=4):
        p = manager.find_file_on_disk(num)
        if p and os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                recent_htmls.append(f.read())
    primary_map = {}
    for seg_name, variants in grouped.items():
        if len(variants) == 1:
            primary_map[seg_name] = next(iter(variants))
            continue
        rx = re.compile(rf"<!--\s*СЕГМЕНТ\s+{re.escape(seg_name)}\s+НАЧАЛО\s*-->.*?<!--\s*СЕГМЕНТ\s+{re.escape(seg_name)}\s+КОНЕЦ\s*-->", re.DOTALL | re.IGNORECASE)
        hist_norms = {normalize_code(m.group(0)) for h in recent_htmls for m in [rx.search(h)] if m}
        fresh = [v for v in variants if normalize_code(v) not in hist_norms]
        primary_map[seg_name] = next(iter(fresh)) if fresh else variants[-1]
    return [(primary_map, "")]
# @/ANCHOR:2F.2
# @ANCHOR:2F.3 (def apply_html_segment_map)
def apply_html_segment_map(base_html, segment_map):
    plain_items = [(seg_key, full_block) for seg_key, full_block in segment_map.items()]
    return _apply_structural_segment_merge(base_html, plain_items, is_html=True) if plain_items else (base_html, [])
# @/ANCHOR:2F.3
# @ANCHOR:2F.4 (def apply_sectioned_diffs)
def apply_sectioned_diffs(html_text, py_text, raw_pasted):
    headers = list(SECTION_HEADER_PATTERN.finditer(raw_pasted))
    if not headers:
        return html_text, py_text, [], [], None
    updated_html, updated_py = html_text, py_text
    site_hits, srv_hits, all_errors = [], [], []
    for i, h in enumerate(headers):
        target_kind, subtitle = h.group(1).upper(), h.group(2).strip()
        start_pos = h.end()
        end_pos = headers[i + 1].start() if i + 1 < len(headers) else len(raw_pasted)
        pairs = list(DIFF_PAIR_PATTERN.finditer(raw_pasted[start_pos:end_pos]))
        if not pairs:
            continue
        if target_kind == "SITE":
            seg_m = re.search(r"СЕГМЕНТ\s+([A-Za-zА-Яа-я0-9_-]+)", subtitle, re.IGNORECASE)
            if seg_m:
                seg_id = seg_m.group(1).upper()
                seg_regex = re.compile(rf"(<!--\s*СЕГМЕНТ\s+{re.escape(seg_id)}\s+НАЧАЛО\s*-->)(.*?)(<!--\s*СЕГМЕНТ\s+{re.escape(seg_id)}\s+КОНЕЦ\s*-->)", re.DOTALL | re.IGNORECASE)
                seg_match = seg_regex.search(updated_html)
                if not seg_match:
                    all_errors.append(f"В index.html не найден СЕГМЕНТ {seg_id}")
                    continue
                s_head, s_body, s_foot = seg_match.group(1), seg_match.group(2), seg_match.group(3)
                for p_idx, pair in enumerate(pairs, 1):
                    s_body, err = smart_replace_in_text(s_body, pair.group(1), pair.group(2))
                    if err:
                        all_errors.append(f"[SITE] СЕГМЕНТ {seg_id} (блок {p_idx}): {err}")
                updated_html = seg_regex.sub(lambda _: f"{s_head}{s_body}{s_foot}", updated_html, count=1)
                if f"{seg_id} (патч)" not in site_hits:
                    site_hits.append(f"{seg_id} (патч)")
            else:
                for p_idx, pair in enumerate(pairs, 1):
                    updated_html, err = smart_replace_in_text(updated_html, pair.group(1), pair.group(2))
                    if err:
                        all_errors.append(f"[SITE] (блок {p_idx}): {err}")
                site_hits.append(subtitle or "HTML-патч")
        elif target_kind == "SERVER":
            if not updated_py:
                all_errors.append("Не найден server.py")
                continue
            for p_idx, pair in enumerate(pairs, 1):
                updated_py, err = smart_replace_in_text(updated_py, pair.group(1), pair.group(2))
                if err:
                    all_errors.append(f"[SERVER] (блок {p_idx}): {err}")
            srv_hits.append(subtitle.replace("server.py", "").strip(" —-:") or "патч")
    if all_errors:
        return None, None, site_hits, srv_hits, "; ".join(all_errors)
    return updated_html, updated_py, site_hits, srv_hits, None
# @/ANCHOR:2F.4
# СЕГМЕНТ 2F КОНЕЦ
# СЕГМЕНТ 3A НАЧАЛО
# @ANCHOR:3A.1 (class MobileTreeView)
class MobileTreeView(ft.Container):
    def __init__(self, page: ft.Page, kind, title, hot_color, active_bg, target_rgb, prefix_tag, get_mgr, on_refresh_all):
        super().__init__(expand=True)
        self.page_ref = page
        self.kind = kind
        self.title = title
        self.hot_color = hot_color
        self.active_bg = active_bg
        self.target_rgb = target_rgb
        self.prefix_tag = prefix_tag
        self.get_mgr = get_mgr
        self.on_refresh_all = on_refresh_all

        self.selected_num = None
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 20.0
        self.node_boxes = {}

        self.info_text = ft.Text(f"{self.title}", size=14, weight=ft.FontWeight.BOLD, color=self.hot_color)
        self.btn_checkout = ft.ElevatedButton(
            "🎯 Взять за основу", bgcolor="#16a34a", color="white", visible=False, on_click=self._on_checkout_click
        )
        self.btn_rename = ft.OutlinedButton(
            "✏️ Подпись", visible=False, on_click=self._on_rename_click
        )

        self.canvas = cv.Canvas(shapes=[], expand=True)
        self.gesture = ft.GestureDetector(
            content=self.canvas,
            on_tap_up=self._on_tap,
            on_pan_update=self._on_pan,
            expand=True,
        )

        zoom_controls = ft.Row(
            [
                ft.IconButton(ft.Icons.ZOOM_OUT, icon_color="white", bgcolor="#1e293b", on_click=lambda e: self._change_zoom(1 / 1.25)),
                ft.IconButton(ft.Icons.CENTER_FOCUS_STRONG, icon_color="white", bgcolor="#1e293b", on_click=self._reset_view),
                ft.IconButton(ft.Icons.ZOOM_IN, icon_color="white", bgcolor="#1e293b", on_click=lambda e: self._change_zoom(1.25)),
            ],
            spacing=8,
        )

        top_panel = ft.Container(
            padding=ft.padding.symmetric(horizontal=10, vertical=6),
            bgcolor="#0f172a",
            content=ft.Column([
                ft.Row([self.info_text], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Row([self.btn_checkout, self.btn_rename], spacing=8)
            ], spacing=4)
        )

        stack = ft.Stack(
            [
                ft.Container(content=self.gesture, bgcolor="#0b0e14", expand=True),
                ft.Container(content=zoom_controls, right=14, bottom=14),
            ],
            expand=True,
        )

        self.content = ft.Column([top_panel, stack], spacing=0, expand=True)

    def _change_zoom(self, factor):
        self.zoom = max(0.15, min(5.0, self.zoom * factor))
        self.render_tree()

    def _reset_view(self, e=None):
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 20.0
        self.render_tree()

    def _on_pan(self, e: ft.DragUpdateEvent):
        self.pan_x += e.delta_x
        self.pan_y += e.delta_y
        self.render_tree()

    def _on_tap(self, e: ft.TapEvent):
        lx, ly = e.local_x, e.local_y
        clicked = None
        for num, (x1, y1, x2, y2) in self.node_boxes.items():
            if x1 <= lx <= x2 and y1 <= ly <= y2:
                clicked = num
                break
        if clicked is not None:
            self.selected_num = clicked
            self.render_tree()

    def _on_checkout_click(self, e):
        if self.selected_num is None:
            return
        mgr = self.get_mgr()
        if mgr.checkout_iteration(self.selected_num):
            if self.kind == "SITE" and app_instance:
                app_instance.trigger_reload()
            self.on_refresh_all(f"🎯 Ветвь {self.prefix_tag}{self.selected_num} взята за основу.")

    def _on_rename_click(self, e):
        if self.selected_num is None:
            return
        mgr = self.get_mgr()
        old_note = mgr.nodes.get(str(self.selected_num), {}).get("note", "")
        tf = ft.TextField(value=old_note, label="Подпись итерации", autofocus=True)

        def save_note(ev):
            mgr.rename_note(self.selected_num, tf.value or "")
            self.page_ref.pop_dialog()
            self.on_refresh_all(f"✏️ Подпись {self.prefix_tag}{self.selected_num} обновлена.")

        dlg = ft.AlertDialog(
            title=ft.Text(f"Пометка для {self.prefix_tag}{self.selected_num}"),
            content=tf,
            actions=[
                ft.TextButton("Отмена", on_click=lambda ev: self.page_ref.pop_dialog()),
                ft.ElevatedButton("Сохранить", on_click=save_note),
            ],
        )
        self.page_ref.show_dialog(dlg)

    def _get_day_color(self, day_ord, unique_days):
        tr, tg, tb = self.target_rgb
        if day_ord <= 0 or not unique_days:
            r = int(14 + (tr - 14) * 0.85)
            g = int(18 + (tg - 18) * 0.85)
            b = int(26 + (tb - 26) * 0.85)
            return f"#{r:02x}{g:02x}{b:02x}"
        idx = unique_days.index(day_ord)
        total = len(unique_days)
        t = 0.85 if total == 1 else (0.14 + 0.86 * (idx / float(total - 1)))
        r = int(12 + (tr - 12) * t)
        g = int(16 + (tg - 16) * t)
        b = int(24 + (tb - 24) * t)
        return f"#{r:02x}{g:02x}{b:02x}"
# @/ANCHOR:3A.1
# СЕГМЕНТ 3A КОНЕЦ
# СЕГМЕНТ 3B НАЧАЛО
    # @ANCHOR:3B.1 (def render_tree)
    def render_tree(self):
        mgr = self.get_mgr()
        nodes = mgr.nodes
        self.node_boxes.clear()
        shapes = []

        if self.selected_num is None or str(self.selected_num) not in nodes:
            self.selected_num = mgr.active_num

        if self.selected_num is not None and str(self.selected_num) in nodes:
            note = nodes[str(self.selected_num)].get("note", "")
            act_mark = " (Активна)" if self.selected_num == mgr.active_num else ""
            self.info_text.value = f"{self.title}: {self.prefix_tag}{self.selected_num} {note}{act_mark}"
            self.btn_checkout.visible = (self.selected_num != mgr.active_num)
            self.btn_rename.visible = True
        else:
            self.info_text.value = f"{self.title}: нет файлов"
            self.btn_checkout.visible = False
            self.btn_rename.visible = False

        if not nodes:
            self.canvas.shapes = shapes
            if self.page_ref:
                self.update()
            return

        children_map, roots = {}, []
        for num in sorted(int(k) for k in nodes.keys()):
            parent = nodes[str(num)].get("parent")
            if parent and str(parent) in nodes:
                children_map.setdefault(int(parent), []).append(num)
            else:
                roots.append(num)

        x_step, y_step = 135, 58
        positions, current_col = {}, [0]

        def layout(num, depth):
            kids = children_map.get(num, [])
            if not kids:
                x = current_col[0] * x_step
                current_col[0] += 1
            else:
                kid_xs = []
                for k in kids:
                    layout(k, depth + 1)
                    kid_xs.append(positions[k][0])
                x = sum(kid_xs) / len(kid_xs)
            positions[num] = (x, depth * y_step)

        for r in roots:
            layout(r, 0)

        all_xs = [p[0] for p in positions.values()]
        tree_mid_x = (min(all_xs) + max(all_xs)) / 2.0 if all_xs else 0.0
        screen_w = self.page_ref.width if (self.page_ref and self.page_ref.width) else 380
        center_shift_x = (screen_w / 2.0) - (tree_mid_x * self.zoom) + self.pan_x
        top_offset_y = 35 * self.zoom + self.pan_y

        active_chain = set()
        curr = str(mgr.active_num) if mgr.active_num else None
        while curr and curr in nodes:
            active_chain.add(int(curr))
            curr = nodes[curr].get("parent")

        node_days = {}
        for num_str in nodes:
            p = mgr.find_file_on_disk(int(num_str))
            try:
                ts = os.path.getmtime(p) if p and os.path.exists(p) else 0
                node_days[int(num_str)] = date.fromtimestamp(ts).toordinal() if ts > 0 else 0
            except Exception:
                node_days[int(num_str)] = 0
        unique_days = sorted({d for d in node_days.values() if d > 0})

        for num, (x1, y1) in positions.items():
            px1 = x1 * self.zoom + center_shift_x
            py1 = y1 * self.zoom + top_offset_y
            for kid in children_map.get(num, []):
                x2, y2 = positions[kid]
                px2 = x2 * self.zoom + center_shift_x
                py2 = y2 * self.zoom + top_offset_y
                is_hot = (num in active_chain and kid in active_chain)
                lc = self.hot_color if is_hot else "#334155"
                lw = max(1.5, (3.0 if is_hot else 1.8) * self.zoom)
                mid_y = (py1 + py2) / 2.0
                paint = ft.Paint(color=lc, stroke_width=lw, style=ft.PaintingStyle.STROKE)
                shapes.append(cv.Line(px1, py1, px1, mid_y, paint=paint))
                shapes.append(cv.Line(px1, mid_y, px2, mid_y, paint=paint))
                shapes.append(cv.Line(px2, mid_y, px2, py2, paint=paint))

        font_sz = max(9, int(round(11 * self.zoom)))
        for num, (x, y) in positions.items():
            cx = x * self.zoom + center_shift_x
            cy = y * self.zoom + top_offset_y
            note = nodes[str(num)].get("note", "")
            label = f"{self.prefix_tag}{num} {note}".strip()
            if len(label) > 15:
                label = label[:14] + "…"
            hw = max(44, len(label) * 4.2 + 12) * self.zoom
            hh = 16 * self.zoom
            px1, py1, px2, py2 = cx - hw, cy - hh, cx + hw, cy + hh
            self.node_boxes[num] = (px1, py1, px2, py2)

            is_active = (num == mgr.active_num)
            is_selected = (num == self.selected_num)
            if is_active:
                bg_col, brd_col, txt_col = self.active_bg, self.hot_color, "#ffffff"
            elif is_selected:
                bg_col, brd_col, txt_col = "#1e3a8a", "#38bdf8", "#f0f9ff"
            else:
                bg_col = self._get_day_color(node_days.get(num, 0), unique_days)
                brd_col, txt_col = "#64748b", "#e2e8f0"

            shapes.append(cv.Rect(
                x=px1, y=py1, width=px2 - px1, height=py2 - py1, border_radius=8 * self.zoom,
                paint=ft.Paint(color=bg_col, style=ft.PaintingStyle.FILL)
            ))
            shapes.append(cv.Rect(
                x=px1, y=py1, width=px2 - px1, height=py2 - py1, border_radius=8 * self.zoom,
                paint=ft.Paint(color=brd_col, stroke_width=2.0 if (is_active or is_selected) else 1.2, style=ft.PaintingStyle.STROKE)
            ))
            if self.zoom >= 0.45:
                shapes.append(cv.Text(
                    x=cx, y=cy, text=label, alignment=ft.alignment.center,
                    style=ft.TextStyle(size=font_sz, color=txt_col, weight=ft.FontWeight.BOLD if is_active else ft.FontWeight.NORMAL)
                ))

        self.canvas.shapes = shapes
        if self.page_ref:
            self.update()
    # @/ANCHOR:3B.1
# СЕГМЕНТ 3B КОНЕЦ
# СЕГМЕНТ 3C1 НАЧАЛО
# @ANCHOR:3C1.1 (class MobileStudioApp)
class MobileStudioApp:
    def __init__(self, page: ft.Page):
        global app_instance
        app_instance = self
        self.page = page
        self.page.title = "Studio Conveyor"
        self.page.theme_mode = ft.ThemeMode.DARK
        self.page.bgcolor = "#0b0e14"
        self.page.padding = 0

        self.base_dir = self.page.client_storage.get("base_dir") or DEFAULT_WORK_DIR
        self.chunk_lines = int(self.page.client_storage.get("chunk_lines") or 50)
        self._init_managers()

        self.header_info = ft.Text("", size=12, weight=ft.FontWeight.BOLD, color="#10b981")
        self.status_text = ft.Text("Готов к работе.", size=13, weight=ft.FontWeight.BOLD, color="#e2e8f0")
        self.status_box = ft.Container(
            content=self.status_text, padding=10, bgcolor="#1e293b", border_radius=8
        )

        self.code_input = ft.TextField(
            multiline=True,
            min_lines=10,
            max_lines=16,
            hint_text="Вставьте сегменты, якоря @ANCHOR или блоки БЫЛО/СТАЛО...",
            text_style=ft.TextStyle(font_family="monospace", size=12),
            border_color="#334155",
            bgcolor="#0f172a",
            on_change=self._on_code_change,
            expand=True,
        )

        btn_paste = ft.ElevatedButton("📋 Вставить", bgcolor="#2563eb", color="white", on_click=self._on_paste_click)
        btn_clear = ft.OutlinedButton("🗑️ Очистить", on_click=self._on_clear_click)
        btn_anchors = ft.ElevatedButton("🔑 Якоря", bgcolor="#334155", color="white", on_click=self._on_inject_anchors)
        btn_preview = ft.OutlinedButton("🌐 Браузер", on_click=self._open_browser)
        btn_build = ft.ElevatedButton(
            "⚡ Собрать и обновить",
            bgcolor="#16a34a",
            color="white",
            height=48,
            style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10)),
            on_click=self._on_build_all,
        )

        build_tab = ft.Container(
            padding=12,
            expand=True,
            content=ft.Column(
                [
                    self.header_info,
                    ft.Row([btn_paste, btn_clear, btn_anchors, btn_preview], wrap=True, spacing=6),
                    self.code_input,
                    self.status_box,
                    ft.Row([ft.Container(content=btn_build, expand=True)]),
                ],
                spacing=10,
                expand=True,
            ),
        )

        self.tree_site = MobileTreeView(
            self.page, "SITE", "🌐 Сайт", "#10b981", "#064e3b", (21, 128, 61), "#",
            lambda: self.site_manager, self._refresh_all
        )
        self.tree_srv = MobileTreeView(
            self.page, "SRV", "⚙️ Сервер", "#f59e0b", "#452c10", (130, 88, 38), "S-",
            lambda: self.srv_manager, self._refresh_all
        )
        self.tree_studio = MobileTreeView(
            self.page, "STUDIO", "🛠️ Студия", "#a855f7", "#581c87", (147, 51, 234), "v",
            lambda: self.studio_manager, self._refresh_all
        )

        self.path_field = ft.TextField(label="Рабочая папка проекта в памяти телефона", value=self.base_dir)
        self.chunk_field = ft.TextField(label="Шаг строк для расстановки якорей", value=str(self.chunk_lines), keyboard_type=ft.KeyboardType.NUMBER)
        settings_tab = ft.Container(
            padding=16,
            expand=True,
            content=ft.Column([
                ft.Text("⚙️ Настройки конвейера", size=18, weight=ft.FontWeight.BOLD),
                self.path_field,
                self.chunk_field,
                ft.ElevatedButton("💾 Сохранить настройки", bgcolor="#2563eb", color="white", on_click=self._save_settings),
                ft.Divider(),
                ft.Text(
                    "Разрешите приложению «Доступ ко всем файлам» в настройках Android, чтобы создавать папки с итерациями.",
                    size=12, color="#94a3b8"
                ),
            ], spacing=14)
        )

        self.tabs_content = [build_tab, self.tree_site, self.tree_srv, self.tree_studio, settings_tab]
        self.body_host = ft.Container(content=self.tabs_content[0], expand=True)

        self.nav_bar = ft.NavigationBar(
            selected_index=0,
            bgcolor="#0f172a",
            on_change=self._on_nav_change,
            destinations=[
                ft.NavigationBarDestination(icon=ft.Icons.BOLT, label="Сборка"),
                ft.NavigationBarDestination(icon=ft.Icons.LANGUAGE, label="Сайт"),
                ft.NavigationBarDestination(icon=ft.Icons.SETTINGS_ETHERNET, label="Сервер"),
                ft.NavigationBarDestination(icon=ft.Icons.BUILD, label="Студия"),
                ft.NavigationBarDestination(icon=ft.Icons.TUNE, label="Путь"),
            ],
        )

        self.page.add(ft.SafeArea(content=self.body_host, expand=True), self.nav_bar)
        self._refresh_all()

    def _init_managers(self):
        self.main_file = os.path.join(self.base_dir, "index.html")
        self.cad_server_py = os.path.join(self.base_dir, "CAD_Server", "server.py")
        self.studio_file = os.path.join(self.base_dir, "studio_source.pyw")

        self.site_manager = IterationManager(os.path.join(self.base_dir, "Итерации"), os.path.join(self.base_dir, "tree.json"), self.main_file, ".html", 500)
        self.srv_manager = IterationManager(os.path.join(self.base_dir, "Итерации_сервер"), os.path.join(self.base_dir, "tree_server.json"), self.cad_server_py, ".py", 1)
        self.studio_manager = IterationManager(os.path.join(self.base_dir, "Итерации_студия"), os.path.join(self.base_dir, "tree_studio.json"), self.studio_file, ".pyw", 1, flat_mode=True)

    def _save_settings(self, e):
        new_dir = (self.path_field.value or "").strip() or DEFAULT_WORK_DIR
        try:
            new_chunk = max(5, min(500, int(self.chunk_field.value or 50)))
        except Exception:
            new_chunk = 50
        self.base_dir = new_dir
        self.chunk_lines = new_chunk
        self.page.client_storage.set("base_dir", self.base_dir)
        self.page.client_storage.set("chunk_lines", self.chunk_lines)
        self._init_managers()
        self._refresh_all("✅ Настройки сохранены и папки синхронизированы.")
# @/ANCHOR:3C1.1
# СЕГМЕНТ 3C1 КОНЕЦ
# СЕГМЕНТ 3C2 НАЧАЛО
    # @ANCHOR:3C2.1 (def _on_nav_change)
    def _on_nav_change(self, e):
        idx = e.control.selected_index
        self.body_host.content = self.tabs_content[idx]
        if idx == 1:
            self.tree_site.render_tree()
        elif idx == 2:
            self.tree_srv.render_tree()
        elif idx == 3:
            self.tree_studio.render_tree()
        self.page.update()

    def set_status(self, msg, is_err=False):
        self.status_text.value = msg
        self.status_text.color = "#fca5a5" if is_err else "#86efac"
        self.status_box.bgcolor = "#450a0a" if is_err else "#1e293b"
        self.page.update()

    def trigger_reload(self):
        global current_version_token
        with state_lock:
            current_version_token += 1

    async def _open_browser(self, e=None):
        await self.page.launch_url(f"http://127.0.0.1:{PORT}/")

    def _refresh_all(self, status_msg=None):
        self.site_manager.load_and_sync()
        self.srv_manager.load_and_sync()
        self.studio_manager.load_and_sync()
        s_act = f"#{self.site_manager.active_num}" if self.site_manager.active_num else "нет"
        srv_act = f"S-{self.srv_manager.active_num}" if self.srv_manager.active_num else "нет"
        st_act = f"v{self.studio_manager.active_num}" if self.studio_manager.active_num else "нет"
        self.header_info.value = f"🟢 Сайт: {s_act}  |  🟠 Сервер: {srv_act}  |  🟣 Студия: {st_act}"
        if self.nav_bar.selected_index == 1:
            self.tree_site.render_tree()
        elif self.nav_bar.selected_index == 2:
            self.tree_srv.render_tree()
        elif self.nav_bar.selected_index == 3:
            self.tree_studio.render_tree()
        if status_msg:
            self.set_status(status_msg, is_err=False)
        else:
            self.page.update()

    async def _on_paste_click(self, e):
        clip = await ft.Clipboard().get()
        if not clip:
            self.set_status("⚠️ Буфер обмена пуст.", is_err=True)
            return
        cur = (self.code_input.value or "").strip()
        self.code_input.value = clip if not cur else (cur + "\n\n" + clip)
        self._on_code_change(None)

    def _on_clear_click(self, e):
        self.code_input.value = ""
        self.set_status("Поле очищено.")

    def _on_code_change(self, e):
        raw = (self.code_input.value or "").strip()
        if not raw:
            self.set_status("Готов к работе.")
            return
        base_html = open(self.main_file, "r", encoding="utf-8").read() if os.path.exists(self.main_file) else ""
        base_py = open(self.cad_server_py, "r", encoding="utf-8").read() if os.path.exists(self.cad_server_py) else ""
        base_st = open(self.studio_file, "r", encoding="utf-8").read() if os.path.exists(self.studio_file) else ""

        anchor_cmds = parse_anchor_commands(raw)
        if anchor_cmds:
            _, _, _, _, _, _, a_errs = apply_anchors_automatically(base_html, base_py, raw, base_st)
            if a_errs:
                self.set_status("❌ Ошибка якоря: " + " | ".join(a_errs), is_err=True)
            else:
                self.set_status(f"✅ Найдено команд якорей: {len(anchor_cmds)}. Можно собирать.")
            return

        if HTML_SEG_PATTERN.search(raw) or STUDIO_SEG_PATTERN.search(raw):
            self.set_status("✅ Сегменты распознаны. Нажмите «Собрать».")
            return

        if SECTION_HEADER_PATTERN.search(raw):
            _, _, _, _, sec_err = apply_sectioned_diffs(base_html, base_py, raw)
            if sec_err:
                self.set_status(f"❌ Ошибка патча: {sec_err}", is_err=True)
            else:
                self.set_status("✅ Патчи [SITE]/[SERVER] готовы к сборке.")
            return

        if DIFF_PAIR_PATTERN.search(raw):
            self.set_status("✅ Блоки БЫЛО/СТАЛО найдены. Можно собирать.")
        else:
            self.set_status("⚠️ Не распознаны сегменты, якоря или блоки БЫЛО/СТАЛО.", is_err=True)
    # @/ANCHOR:3C2.1
# СЕГМЕНТ 3C2 КОНЕЦ
# СЕГМЕНТ 3C3 НАЧАЛО
    # @ANCHOR:3C3.1 (def _on_inject_anchors)
    def _on_inject_anchors(self, e):
        try:
            self.site_manager.load_and_sync()
            report = []
            if os.path.exists(self.main_file):
                with open(self.main_file, "r", encoding="utf-8") as f:
                    html = f.read()
                anchored_html, cnt = build_anchored_html_text(html, chunk_lines=self.chunk_lines)
                err = validate_html_scripts(anchored_html)
                if err:
                    self.set_status(f"❌ {err}", is_err=True)
                    return
                new_num = self.site_manager.create_iteration(anchored_html, parent=self.site_manager.active_num, note=f"якоря {self.chunk_lines}")
                self.trigger_reload()
                report.append(f"Сайт #{new_num} ({cnt} якорей)")
            self._refresh_all("🔑 " + (" | ".join(report) if report else "Файл index.html не найден"))
        except Exception as ex:
            self.set_status(f"❌ Ошибка: {ex}", is_err=True)

    async def _on_build_all(self, e):
        try:
            raw_pasted = (self.code_input.value or "").strip()
            if not raw_pasted:
                self.trigger_reload()
                await self._open_browser()
                self.set_status(f"🔄 Вкладка #{self.site_manager.active_num} обновлена.")
                return

            base_html = open(self.main_file, "r", encoding="utf-8").read() if os.path.exists(self.main_file) else ""
            base_py = open(self.cad_server_py, "r", encoding="utf-8").read() if os.path.exists(self.cad_server_py) else ""
            base_st = open(self.studio_file, "r", encoding="utf-8").read() if os.path.exists(self.studio_file) else ""

            working_html, working_py, working_st = base_html, base_py, base_st
            site_changes, srv_changes, st_changes = [], [], []

            if STUDIO_SEG_PATTERN.search(raw_pasted):
                incoming = [(m.group(1), m.group(0)) for m in STUDIO_SEG_PATTERN.finditer(raw_pasted)]
                working_st, ids = _apply_structural_segment_merge(working_st, incoming, is_html=False)
                st_changes.extend(ids)

            if SECTION_HEADER_PATTERN.search(raw_pasted):
                working_html, working_py, s_hits, p_hits, sec_err = apply_sectioned_diffs(working_html, working_py, raw_pasted)
                if sec_err:
                    self.set_status(f"❌ {sec_err}", is_err=True)
                    return
                site_changes.extend(s_hits)
                srv_changes.extend(p_hits)

            anchor_cmds = parse_anchor_commands(raw_pasted)
            if anchor_cmds:
                working_html, working_py, working_st, a_site, a_srv, a_st, a_errs = apply_anchors_automatically(
                    working_html, working_py, raw_pasted, working_st
                )
                if a_errs:
                    self.set_status("❌ " + "; ".join(a_errs), is_err=True)
                    return
                site_changes.extend(a_site)
                srv_changes.extend(a_srv)
                st_changes.extend(a_st)

            if not SECTION_HEADER_PATTERN.search(raw_pasted) and not anchor_cmds:
                for idx, pair in enumerate(DIFF_PAIR_PATTERN.finditer(raw_pasted), 1):
                    old_s, new_s = pair.group(1), pair.group(2)
                    res_py, err_py = smart_replace_in_text(working_py, old_s, new_s)
                    if not err_py:
                        working_py = res_py
                        srv_changes.append(f"Diff #{idx}")
                    else:
                        res_html, err_html = smart_replace_in_text(working_html, old_s, new_s)
                        if not err_html:
                            working_html = res_html
                            site_changes.append(f"Diff #{idx}")
                        else:
                            self.set_status(f"❌ Не найден БЫЛО #{idx}", is_err=True)
                            return

            build_plans = resolve_duplicate_html_segments(raw_pasted, self.site_manager)
            if build_plans:
                seg_map, _ = next(iter(build_plans))
                working_html, seg_ids = apply_html_segment_map(working_html, seg_map)
                site_changes.extend(seg_ids)

            report = []
            if st_changes and normalize_code(working_st) != normalize_code(base_st):
                new_k = self.studio_manager.create_iteration(working_st, parent=self.studio_manager.active_num, note=", ".join(st_changes))
                report.append(f"🟣 Студия → v{new_k}")

            if srv_changes and normalize_code(working_py) != normalize_code(base_py):
                new_srv = self.srv_manager.create_iteration(working_py, parent=self.srv_manager.active_num, note=", ".join(srv_changes))
                report.append(f"🟠 Сервер → S-{new_srv}")

            if normalize_code(working_html) != normalize_code(base_html):
                html_err = validate_html_scripts(working_html)
                if html_err:
                    self.set_status(f"❌ {html_err}", is_err=True)
                    return
                new_site = self.site_manager.create_iteration(working_html, parent=self.site_manager.active_num, note=", ".join(site_changes[:3]))
                report.append(f"🟢 Сайт → #{new_site} ({', '.join(site_changes)})")

            if not report:
                self.set_status("⚠️ Изменений не обнаружено или код уже применен.", is_err=True)
                return

            self.code_input.value = ""
            self.trigger_reload()
            self._refresh_all("  |  ".join(report))
        except Exception as ex:
            self.set_status(f"❌ Ошибка сборки: {ex}", is_err=True)

def main(page: ft.Page):
    threading.Thread(target=start_server, daemon=True).start()
    MobileStudioApp(page)

if __name__ == "__main__":
    ft.run(main)
    # @/ANCHOR:3C3.1
# СЕГМЕНТ 3C3 КОНЕЦ
