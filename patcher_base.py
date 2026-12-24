import re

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

_CYR_TO_LAT = {
    "А": "A", "Б": "B", "В": "C", "Г": "G", "Д": "D", "Е": "E",
    "Ё": "E", "Ж": "J", "З": "Z", "И": "I", "Й": "I", "К": "K",
    "Л": "L", "М": "M", "Н": "N", "О": "O", "П": "P", "Р": "R",
    "С": "C", "Т": "T", "У": "U", "Ф": "F", "Х": "H", "Ц": "C",
    "Ч": "H", "Ш": "S", "Щ": "S", "Ъ": "X", "Ы": "Y", "Ь": "X",
    "Э": "E", "Ю": "U", "Я": "Y"
}
_ENG_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

def normalize_code(text):
    if not text:
        return ""
    return "\n".join(line.rstrip() for line in text.strip().splitlines())

def _strip_seg_wrappers(block_text):
    lines = block_text.strip().splitlines()
    if lines and re.match(r"^\s*(?:<!--\s*|#\s*)СЕГМЕНТ\s+[A-Za-zА-Яа-я0-9_-]+\s+НАЧАЛО", lines[0], re.IGNORECASE):
        lines = lines[1:]
    if lines and re.match(r"^\s*(?:<!--\s*|#\s*)СЕГМЕНТ\s+[A-Za-zА-Яа-я0-9_-]+\s+КОНЕЦ", lines[-1], re.IGNORECASE):
        lines = lines[:-1]
    return "\n".join(line.rstrip() for line in lines).strip("\r\n")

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
        s_line, e_line = match_spans[0]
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

def _letter_rank(ch):
    c = ch.upper()
    return (0, _ENG_ALPHABET.index(c)) if c in _ENG_ALPHABET else (1, ord(c))

def _norm_seg_id(seg_id):
    if isinstance(seg_id, (tuple, list)):
        seg_id = seg_id[0] if seg_id else ""
    up = str(seg_id or "").strip().upper()
    out = [_CYR_TO_LAT.get(ch, ch) for ch in up if ch not in ("-", "_")]
    return re.sub(r"^0+(\d)", r"\1", "".join(out))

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

def _is_delete_marker(body_text):
    cleaned = re.sub(r"<!--.*?-->|/\*.*?\*/|#[^\r\n]*|//[^\r\n]*", "", body_text or "", flags=re.DOTALL).strip()
    return cleaned.upper() in ("DELETE", "DEL", "УДАЛИТЬ", "DROP", "NONE")

def _is_seg_prefix(parent_id, child_id):
    if len(parent_id) >= len(child_id) or not child_id.startswith(parent_id):
        return False
    p_last = parent_id[-1]
    c_next = child_id[len(parent_id)]
    return (p_last.isdigit() and c_next.isalpha()) or (p_last.isalpha() and c_next.isdigit())

def normalize_anchor_id(aid):
    s = str(aid or "").strip()
    if "." in s:
        left, right = s.split(".", 1)
        return f"{left.upper()}.{right.lower()}"
    return s
