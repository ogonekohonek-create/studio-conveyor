import os
from datetime import date

def get_day_color(target_rgb, day_ord, unique_days):
    tr, tg, tb = target_rgb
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

def compute_tree_layout(mgr):
    nodes = mgr.nodes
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
    return children_map, positions, active_chain, node_days, unique_days
