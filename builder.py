import os
from patcher_base import (
    STUDIO_SEG_PATTERN, HTML_SEG_PATTERN, SECTION_HEADER_PATTERN, DIFF_PAIR_PATTERN,
    normalize_code, smart_replace_in_text
)
from anchors import build_anchored_html_text, validate_html_scripts
from anchor_apply import parse_anchor_commands
from segment_merge import (
    apply_anchors_automatically, _apply_structural_segment_merge,
    resolve_duplicate_html_segments, apply_html_segment_map
)
from diff_apply import apply_sectioned_diffs

def validate_input_text(app, raw):
    if not raw:
        return "Готов к работе.", False
    base_html = open(app.main_file, "r", encoding="utf-8").read() if os.path.exists(app.main_file) else ""
    base_py = open(app.cad_server_py, "r", encoding="utf-8").read() if os.path.exists(app.cad_server_py) else ""
    base_st = open(app.studio_file, "r", encoding="utf-8").read() if os.path.exists(app.studio_file) else ""
    if parse_anchor_commands(raw):
        _, _, _, _, _, _, a_errs = apply_anchors_automatically(base_html, base_py, raw, base_st)
        return ("❌ Ошибка якоря: " + " | ".join(a_errs), True) if a_errs else ("✅ Команды якорей готовы.", False)
    if HTML_SEG_PATTERN.search(raw) or STUDIO_SEG_PATTERN.search(raw):
        return "✅ Сегменты распознаны. Нажмите «Собрать».", False
    if SECTION_HEADER_PATTERN.search(raw):
        _, _, _, _, sec_err = apply_sectioned_diffs(base_html, base_py, raw)
        return (f"❌ {sec_err}", True) if sec_err else ("✅ Патчи готовы.", False)
    return ("✅ Блоки БЫЛО/СТАЛО найдены.", False) if DIFF_PAIR_PATTERN.search(raw) else ("⚠️ Формат не распознан.", True)

def run_inject_anchors(app):
    app.site_manager.load_and_sync()
    if not os.path.exists(app.main_file):
        return None, "❌ Файл index.html не найден"
    with open(app.main_file, "r", encoding="utf-8") as f:
        html = f.read()
    anchored_html, cnt = build_anchored_html_text(html, chunk_lines=app.chunk_lines)
    err = validate_html_scripts(anchored_html)
    if err:
        return None, f"❌ {err}"
    new_num = app.site_manager.create_iteration(anchored_html, parent=app.site_manager.active_num, note=f"якоря {app.chunk_lines}")
    return f"🔑 Сайт #{new_num} ({cnt} якорей)", None

def run_build_pipeline(app, raw_pasted):
    base_html = open(app.main_file, "r", encoding="utf-8").read() if os.path.exists(app.main_file) else ""
    base_py = open(app.cad_server_py, "r", encoding="utf-8").read() if os.path.exists(app.cad_server_py) else ""
    base_st = open(app.studio_file, "r", encoding="utf-8").read() if os.path.exists(app.studio_file) else ""
    working_html, working_py, working_st = base_html, base_py, base_st
    site_changes, srv_changes, st_changes = [], [], []

    if STUDIO_SEG_PATTERN.search(raw_pasted):
        incoming = [(m.group(1), m.group(0)) for m in STUDIO_SEG_PATTERN.finditer(raw_pasted)]
        working_st, ids = _apply_structural_segment_merge(working_st, incoming, is_html=False)
        st_changes.extend(ids)

    if SECTION_HEADER_PATTERN.search(raw_pasted):
        working_html, working_py, s_hits, p_hits, sec_err = apply_sectioned_diffs(working_html, working_py, raw_pasted)
        if sec_err:
            return None, f"❌ {sec_err}"
        site_changes.extend(s_hits); srv_changes.extend(p_hits)

    anchor_cmds = parse_anchor_commands(raw_pasted)
    if anchor_cmds:
        working_html, working_py, working_st, a_site, a_srv, a_st, a_errs = apply_anchors_automatically(working_html, working_py, raw_pasted, working_st)
        if a_errs:
            return None, "❌ " + "; ".join(a_errs)
        site_changes.extend(a_site); srv_changes.extend(a_srv); st_changes.extend(a_st)

    if not SECTION_HEADER_PATTERN.search(raw_pasted) and not anchor_cmds:
        for idx, pair in enumerate(DIFF_PAIR_PATTERN.finditer(raw_pasted), 1):
            res_py, err_py = smart_replace_in_text(working_py, pair.group(1), pair.group(2))
            if not err_py:
                working_py = res_py; srv_changes.append(f"Diff #{idx}")
            else:
                res_html, err_html = smart_replace_in_text(working_html, pair.group(1), pair.group(2))
                if not err_html:
                    working_html = res_html; site_changes.append(f"Diff #{idx}")
                else:
                    return None, f"❌ Не найден БЫЛО #{idx}"

    build_plans = resolve_duplicate_html_segments(raw_pasted, app.site_manager)
    if build_plans:
        seg_map, _ = next(iter(build_plans))
        working_html, seg_ids = apply_html_segment_map(working_html, seg_map)
        site_changes.extend(seg_ids)

    report = []
    if st_changes and normalize_code(working_st) != normalize_code(base_st):
        new_k = app.studio_manager.create_iteration(working_st, parent=app.studio_manager.active_num, note=", ".join(st_changes))
        report.append(f"🟣 Студия → v{new_k}")
    if srv_changes and normalize_code(working_py) != normalize_code(base_py):
        new_srv = app.srv_manager.create_iteration(working_py, parent=app.srv_manager.active_num, note=", ".join(srv_changes))
        report.append(f"🟠 Сервер → S-{new_srv}")
    if normalize_code(working_html) != normalize_code(base_html):
        html_err = validate_html_scripts(working_html)
        if html_err:
            return None, f"❌ {html_err}"
        new_site = app.site_manager.create_iteration(working_html, parent=app.site_manager.active_num, note=", ".join(site_changes[:3]))
        report.append(f"🟢 Сайт → #{new_site} ({', '.join(site_changes)})")

    return ("  |  ".join(report), None) if report else (None, "⚠️ Изменений не обнаружено.")
