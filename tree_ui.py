import flet as ft
import flet.canvas as cv
import engine
from tree_layout import get_day_color, compute_tree_layout

Btn = getattr(ft, "Button", None) or getattr(ft, "ElevatedButton")
CENTER_ALIGN = ft.Alignment.CENTER if hasattr(ft, "Alignment") else ft.alignment.center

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
        self.btn_checkout = Btn("🎯 Взять за основу", bgcolor="#16a34a", color="white", visible=False, on_click=self._on_checkout_click)
        self.btn_rename = ft.OutlinedButton("✏️ Подпись", visible=False, on_click=self._on_rename_click)
        self.canvas = cv.Canvas(shapes=[], expand=True)
        self.gesture = ft.GestureDetector(content=self.canvas, on_tap_up=self._on_tap, on_pan_update=self._on_pan, expand=True)

        zoom_controls = ft.Row([
            ft.IconButton(ft.Icons.ZOOM_OUT, icon_color="white", bgcolor="#1e293b", on_click=lambda e: self._change_zoom(1 / 1.25)),
            ft.IconButton(ft.Icons.CENTER_FOCUS_STRONG, icon_color="white", bgcolor="#1e293b", on_click=self._reset_view),
            ft.IconButton(ft.Icons.ZOOM_IN, icon_color="white", bgcolor="#1e293b", on_click=lambda e: self._change_zoom(1.25)),
        ], spacing=8)

        top_panel = ft.Container(
            padding=8,
            bgcolor="#0f172a",
            content=ft.Column([ft.Row([self.info_text]), ft.Row([self.btn_checkout, self.btn_rename], spacing=8)], spacing=4)
        )
        stack = ft.Stack([ft.Container(content=self.gesture, bgcolor="#0b0e14", expand=True), ft.Container(content=zoom_controls, right=14, bottom=14)], expand=True)
        self.content = ft.Column([top_panel, stack], spacing=0, expand=True)

    def _change_zoom(self, factor):
        self.zoom = max(0.15, min(5.0, self.zoom * factor))
        self.render_tree()

    def _reset_view(self, e=None):
        self.zoom, self.pan_x, self.pan_y = 1.0, 0.0, 20.0
        self.render_tree()

    def _on_pan(self, e: ft.DragUpdateEvent):
        self.pan_x += e.delta_x
        self.pan_y += e.delta_y
        self.render_tree()

    def _on_tap(self, e: ft.TapEvent):
        for num, (x1, y1, x2, y2) in self.node_boxes.items():
            if x1 <= e.local_x <= x2 and y1 <= e.local_y <= y2:
                self.selected_num = num
                self.render_tree()
                break

    def _on_checkout_click(self, e):
        if self.selected_num is None:
            return
        if self.get_mgr().checkout_iteration(self.selected_num):
            if self.kind == "SITE" and engine.app_instance:
                engine.app_instance.trigger_reload()
            self.on_refresh_all(f"🎯 Ветвь {self.prefix_tag}{self.selected_num} взята за основу.")

    def _on_rename_click(self, e):
        if self.selected_num is None:
            return
        mgr = self.get_mgr()
        tf = ft.TextField(value=mgr.nodes.get(str(self.selected_num), {}).get("note", ""), label="Подпись итерации", autofocus=True)
        def save_note(ev):
            mgr.rename_note(self.selected_num, tf.value or "")
            self.page_ref.pop_dialog()
            self.on_refresh_all(f"✏️ Подпись {self.prefix_tag}{self.selected_num} обновлена.")
        dlg = ft.AlertDialog(
            title=ft.Text(f"Пометка для {self.prefix_tag}{self.selected_num}"),
            content=tf,
            actions=[ft.TextButton("Отмена", on_click=lambda ev: self.page_ref.pop_dialog()), Btn("Сохранить", on_click=save_note)],
        )
        self.page_ref.show_dialog(dlg)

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

        children_map, positions, active_chain, node_days, unique_days = compute_tree_layout(mgr)
        all_xs = [p[0] for p in positions.values()]
        tree_mid_x = (min(all_xs) + max(all_xs)) / 2.0 if all_xs else 0.0
        screen_w = self.page_ref.width if (self.page_ref and self.page_ref.width) else 380
        shift_x = (screen_w / 2.0) - (tree_mid_x * self.zoom) + self.pan_x
        shift_y = 35 * self.zoom + self.pan_y

        for num, (x1, y1) in positions.items():
            px1, py1 = x1 * self.zoom + shift_x, y1 * self.zoom + shift_y
            for kid in children_map.get(num, []):
                x2, y2 = positions[kid]
                px2, py2 = x2 * self.zoom + shift_x, y2 * self.zoom + shift_y
                is_hot = (num in active_chain and kid in active_chain)
                paint = ft.Paint(color=self.hot_color if is_hot else "#334155", stroke_width=max(1.5, (3.0 if is_hot else 1.8) * self.zoom), style=ft.PaintingStyle.STROKE)
                mid_y = (py1 + py2) / 2.0
                shapes.extend([cv.Line(px1, py1, px1, mid_y, paint=paint), cv.Line(px1, mid_y, px2, mid_y, paint=paint), cv.Line(px2, mid_y, px2, py2, paint=paint)])

        font_sz = max(9, int(round(11 * self.zoom)))
        for num, (x, y) in positions.items():
            cx, cy = x * self.zoom + shift_x, y * self.zoom + shift_y
            note = nodes[str(num)].get("note", "")
            label = f"{self.prefix_tag}{num} {note}".strip()
            if len(label) > 15:
                label = label[:14] + "…"
            hw, hh = max(44, len(label) * 4.2 + 12) * self.zoom, 16 * self.zoom
            px1, py1, px2, py2 = cx - hw, cy - hh, cx + hw, cy + hh
            self.node_boxes[num] = (px1, py1, px2, py2)
            is_act, is_sel = (num == mgr.active_num), (num == self.selected_num)
            if is_act:
                bg_col, brd_col, txt_col = self.active_bg, self.hot_color, "#ffffff"
            elif is_sel:
                bg_col, brd_col, txt_col = "#1e3a8a", "#38bdf8", "#f0f9ff"
            else:
                bg_col, brd_col, txt_col = get_day_color(self.target_rgb, node_days.get(num, 0), unique_days), "#64748b", "#e2e8f0"
            shapes.append(cv.Rect(x=px1, y=py1, width=px2 - px1, height=py2 - py1, border_radius=8 * self.zoom, paint=ft.Paint(color=bg_col, style=ft.PaintingStyle.FILL)))
            shapes.append(cv.Rect(x=px1, y=py1, width=px2 - px1, height=py2 - py1, border_radius=8 * self.zoom, paint=ft.Paint(color=brd_col, stroke_width=2.0 if (is_act or is_sel) else 1.2, style=ft.PaintingStyle.STROKE)))
            if self.zoom >= 0.45:
                shapes.append(cv.Text(x=cx, y=cy, text=label, alignment=CENTER_ALIGN, style=ft.TextStyle(size=font_sz, color=txt_col, weight=ft.FontWeight.BOLD if is_act else ft.FontWeight.NORMAL)))
        self.canvas.shapes = shapes
        if self.page_ref:
            self.update()
