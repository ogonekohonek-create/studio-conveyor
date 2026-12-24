import re
from patcher_base import (
    SECTION_HEADER_PATTERN, DIFF_PAIR_PATTERN, smart_replace_in_text
)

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
