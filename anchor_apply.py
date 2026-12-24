import re
from patcher_base import (
    STUDIO_SEG_PATTERN, HTML_SEG_PATTERN, SECTION_HEADER_PATTERN,
    DIFF_PAIR_PATTERN, ANCHOR_PASTE_PATTERN, ANCHOR_ID_RX, ANCHOR_OP_PATTERN,
    _align_python_segment_indent, _seg_sort_key,
    _is_delete_marker, normalize_anchor_id
)
from anchors import _detect_html_anchor_ctx, _format_anchor_bounds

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

def _anchor_sort_key(aid):
    s = normalize_anchor_id(aid)
    if "." in s:
        left, right = s.split(".", 1)
        return (0, _seg_sort_key(left), _seg_sort_key(right))
    return (1, _seg_sort_key(s), ())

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
        first_ctx = matches[named_indices[0]].group(1).lstrip()[:2]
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
            return f"{lines[0]}{_sort_body(''.join(lines[1:-1]))}{lines[-1]}"
        return seg_rx.sub(_sub_py, text)
    return _sort_body(text)

def _format_missing_anchor_hint(ref_id, existing_ids):
    if "." in ref_id:
        prefix = ref_id.split(".", 1)[0] + "."
        neighbors = sorted([x for x in existing_ids if x.startswith(prefix)], key=_anchor_sort_key)
        if neighbors:
            return f"Не найден @ANCHOR:{ref_id} (доступны: {', '.join(neighbors[:8])})"
    return f"Не найден @ANCHOR:{ref_id}"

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
