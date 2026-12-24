import os
import re
from patcher_base import (
    STUDIO_SEG_PATTERN, HTML_SEG_PATTERN, ANCHOR_ID_RX,
    normalize_code, _strip_seg_wrappers, _align_python_segment_indent,
    _norm_seg_id, _seg_sort_key, _is_delete_marker, _is_seg_prefix,
    normalize_anchor_id
)
from anchor_apply import (
    parse_anchor_commands, _format_missing_anchor_hint, _apply_anchor_cmds_to_target
)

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
                if c["op"] == "delete":
                    html_ids.discard(rid)
                else:
                    if c["op"] == "replace" and nid != rid:
                        html_ids.discard(rid)
                    html_ids.add(nid)
                progressed = True
            elif rid in py_ids:
                py_cmds.append(c)
                if c["op"] == "delete":
                    py_ids.discard(rid)
                else:
                    if c["op"] == "replace" and nid != rid:
                        py_ids.discard(rid)
                    py_ids.add(nid)
                progressed = True
            elif rid in st_ids:
                st_cmds.append(c)
                if c["op"] == "delete":
                    st_ids.discard(rid)
                else:
                    if c["op"] == "replace" and nid != rid:
                        st_ids.discard(rid)
                    st_ids.add(nid)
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
    first_start = matches[0].start() if matches else None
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
            primary_map[seg_name] = variants[0]
            continue
        rx = re.compile(rf"<!--\s*СЕГМЕНТ\s+{re.escape(seg_name)}\s+НАЧАЛО\s*-->.*?<!--\s*СЕГМЕНТ\s+{re.escape(seg_name)}\s+КОНЕЦ\s*-->", re.DOTALL | re.IGNORECASE)
        hist_norms = {normalize_code(m.group(0)) for h in recent_htmls for m in [rx.search(h)] if m}
        fresh = [v for v in variants if normalize_code(v) not in hist_norms]
        primary_map[seg_name] = fresh[0] if fresh else variants[-1]
    return [(primary_map, "")]

def apply_html_segment_map(base_html, segment_map):
    plain_items = [(seg_key, full_block) for seg_key, full_block in segment_map.items()]
    return _apply_structural_segment_merge(base_html, plain_items, is_html=True) if plain_items else (base_html, [])
