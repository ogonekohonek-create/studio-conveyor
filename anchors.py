import re
from patcher_base import (
    STUDIO_SEG_PATTERN, HTML_SEG_PATTERN, SECTION_HEADER_PATTERN,
    DIFF_PAIR_PATTERN, ANCHOR_PASTE_PATTERN, ANCHOR_ID_RX, ANCHOR_OP_PATTERN,
    _norm_seg_id, _seg_sort_key, _is_delete_marker, normalize_anchor_id,
    _align_python_segment_indent
)

def _detect_html_anchor_ctx(html_text, pos):
    prefix = html_text[:pos].lower()
    if prefix.rfind("<script") > prefix.rfind("</script>"):
        return "script"
    if prefix.rfind("<style") > prefix.rfind("</style>"):
        return "style"
    return "html"

def _format_anchor_bounds(aid, ctx, label=""):
    lbl = f" ({label})" if label else ""
    if ctx == "script":
        return f"// @ANCHOR:{aid}{lbl}", f"// @/ANCHOR:{aid}"
    if ctx == "style":
        return f"/* @ANCHOR:{aid}{lbl} */", f"/* @/ANCHOR:{aid} */"
    if ctx == "py":
        return f"# @ANCHOR:{aid}{lbl}", f"# @/ANCHOR:{aid}"
    return f"<!-- @ANCHOR:{aid}{lbl} -->", f"<!-- @/ANCHOR:{aid} -->"

def _make_html_anchor_tag(aid, is_close, ctx, label=""):
    prefix = "@/ANCHOR:" if is_close else "@ANCHOR:"
    lbl = f" ({label})" if (label and not is_close) else ""
    if ctx == "script":
        return f"// {prefix}{aid}{lbl}\n"
    if ctx == "style":
        return f"/* {prefix}{aid}{lbl} */\n"
    return f"<!-- {prefix}{aid}{lbl} -->\n"

def _is_safe_split_line(line_str, ctx):
    s = line_str.strip()
    if not s:
        return True
    if ctx == "html":
        return any(s.endswith(t) for t in ("</details>", "</div>", "</section>", "</header>", "</footer>", "</script>", "</style>"))
    return s in ("}", "};", ");") or s.endswith("}")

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

