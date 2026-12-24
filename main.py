import os
import json
import threading
import flet as ft
import flet_permission_handler as fph
import engine
from storage import IterationManager
from builder import validate_input_text, run_inject_anchors, run_build_pipeline
from tree_ui import MobileTreeView

Btn = getattr(ft, "Button", None) or getattr(ft, "ElevatedButton")
CFG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_config.json")
DEFAULT_PHONE_DIR = "/storage/emulated/0/Download/wol/AutoHTML"

class MobileStudioApp:
    def __init__(self, page: ft.Page):
        engine.app_instance = self
        self.page = page
        self.page.title = "Studio Conveyor"
        self.page.theme_mode = ft.ThemeMode.DARK
        self.page.bgcolor = "#0b0e14"
        self.page.padding = 0

        self.perm_handler = fph.PermissionHandler()
        self.page.overlay.append(self.perm_handler)

        cfg = self._load_cfg()
        self.base_dir = cfg.get("base_dir") or DEFAULT_PHONE_DIR
        self.chunk_lines = int(cfg.get("chunk_lines") or 50)
        self._init_managers()

        self.header_info = ft.Text("", size=12, weight=ft.FontWeight.BOLD, color="#10b981")
        self.status_text = ft.Text("Готов к работе.", size=13, weight=ft.FontWeight.BOLD, color="#e2e8f0")
        self.status_box = ft.Container(content=self.status_text, padding=10, bgcolor="#1e293b", border_radius=8)

        self.perm_banner = ft.Container(
            padding=12, bgcolor="#451a03", border_radius=10, visible=False,
            content=ft.Column([
                ft.Text("⚠️ Нет доступа к файлам", size=14, weight=ft.FontWeight.BOLD, color="#fcd34d"),
                ft.Text("Нажмите кнопку ниже и включите переключатель «Доступ ко всем файлам».", size=12, color="#fde68a"),
                Btn("🔓 Разрешить доступ к файлам", bgcolor="#d97706", color="white", on_click=self._request_storage_access),
            ], spacing=6)
        )

        self.code_input = ft.TextField(
            multiline=True, min_lines=9, max_lines=15,
            hint_text="Вставьте сегменты, якоря @ANCHOR или блоки БЫЛО/СТАЛО...",
            text_style=ft.TextStyle(font_family="monospace", size=12),
            border_color="#334155", bgcolor="#0f172a", on_change=self._on_code_change, expand=True,
        )

        btn_paste = Btn("📋 Вставить", bgcolor="#2563eb", color="white", on_click=self._on_paste_click)
        btn_clear = ft.OutlinedButton("🗑️ Очистить", on_click=self._on_clear_click)
        btn_anchors = Btn("🔑 Якоря", bgcolor="#334155", color="white", on_click=self._on_inject_anchors)
        btn_preview = ft.OutlinedButton("🌐 Браузер", on_click=self._open_browser)
        btn_build = Btn(
            "⚡ Собрать и обновить", bgcolor="#16a34a", color="white", height=48,
            style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10)), on_click=self._on_build_all,
        )

        build_tab = ft.Container(
            padding=12, expand=True,
            content=ft.Column([
                self.header_info,
                self.perm_banner,
                ft.Row([btn_paste, btn_clear, btn_anchors, btn_preview], wrap=True, spacing=6),
                self.code_input,
                self.status_box,
                ft.Row([ft.Container(content=btn_build, expand=True)]),
            ], spacing=8, expand=True),
        )

        self.tree_site = MobileTreeView(self.page, "SITE", "🌐 Сайт", "#10b981", "#064e3b", (21, 128, 61), "#", lambda: self.site_manager, self._refresh_all)
        self.tree_srv = MobileTreeView(self.page, "SRV", "⚙️ Сервер", "#f59e0b", "#452c10", (130, 88, 38), "S-", lambda: self.srv_manager, self._refresh_all)
        self.tree_studio = MobileTreeView(self.page, "STUDIO", "🛠️ Студия", "#a855f7", "#581c87", (147, 51, 234), "v", lambda: self.studio_manager, self._refresh_all)

        self.path_field = ft.TextField(label="Рабочая папка проекта в памяти телефона", value=self.base_dir)
        self.chunk_field = ft.TextField(label="Шаг строк для расстановки якорей", value=str(self.chunk_lines), keyboard_type=ft.KeyboardType.NUMBER)
        settings_tab = ft.Container(
            padding=16, expand=True,
            content=ft.Column([
                ft.Text("⚙️ Настройки конвейера", size=18, weight=ft.FontWeight.BOLD),
                self.path_field,
                self.chunk_field,
                ft.Row([
                    Btn("💾 Сохранить", bgcolor="#2563eb", color="white", on_click=self._save_settings),
                    Btn("🔓 Доступ к файлам", bgcolor="#d97706", color="white", on_click=self._request_storage_access),
                ], wrap=True, spacing=8),
                ft.Divider(),
                ft.Text("После включения доступа нажмите «Сохранить» для загрузки веток.", size=12, color="#94a3b8"),
            ], spacing=14)
        )

        self.tabs_content = [build_tab, self.tree_site, self.tree_srv, self.tree_studio, settings_tab]
        self.body_host = ft.Container(content=self.tabs_content[0], expand=True)
        self.nav_bar = ft.NavigationBar(
            selected_index=0, bgcolor="#0f172a", on_change=self._on_nav_change,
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
    def _has_storage_access(self):
        try:
            os.listdir("/storage/emulated/0")
            return True
        except PermissionError:
            return False
        except Exception:
            return True

    async def _request_storage_access(self, e=None):
        try:
            await self.perm_handler.request_permission_async(fph.PermissionType.MANAGE_EXTERNAL_STORAGE)
        except Exception:
            try:
                self.perm_handler.request_permission(fph.PermissionType.MANAGE_EXTERNAL_STORAGE)
            except Exception:
                pass
        self._refresh_all()

    def _load_cfg(self):
        try:
            if os.path.exists(CFG_FILE):
                with open(CFG_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _init_managers(self):
        self.main_file = os.path.join(self.base_dir, "index.html")
        self.cad_server_py = os.path.join(self.base_dir, "CAD_Server", "server.py")
        self.studio_file = os.path.join(self.base_dir, "studio.pyw")
        self.site_manager = IterationManager(os.path.join(self.base_dir, "Итерации"), os.path.join(self.base_dir, "tree.json"), self.main_file, ".html", 500)
        self.srv_manager = IterationManager(os.path.join(self.base_dir, "Итерации_сервер"), os.path.join(self.base_dir, "tree_server.json"), self.cad_server_py, ".py", 1)
        self.studio_manager = IterationManager(os.path.join(self.base_dir, "Итерации_студия"), os.path.join(self.base_dir, "tree_studio.json"), self.studio_file, ".pyw", 1, flat_mode=True)

    def _save_settings(self, e):
        self.base_dir = (self.path_field.value or "").strip() or DEFAULT_PHONE_DIR
        try:
            self.chunk_lines = max(5, min(500, int(self.chunk_field.value or 50)))
        except Exception:
            self.chunk_lines = 50
        try:
            with open(CFG_FILE, "w", encoding="utf-8") as f:
                json.dump({"base_dir": self.base_dir, "chunk_lines": self.chunk_lines}, f)
        except Exception:
            pass
        self._init_managers()
        self._refresh_all("✅ Настройки сохранены и папки синхронизированы.")

    def _on_nav_change(self, e):
        idx = e.control.selected_index
        self.body_host.content = self.tabs_content[idx]
        if idx == 1: self.tree_site.render_tree()
        elif idx == 2: self.tree_srv.render_tree()
        elif idx == 3: self.tree_studio.render_tree()
        self.page.update()

    def set_status(self, msg, is_err=False):
        self.status_text.value = msg
        self.status_text.color = "#fca5a5" if is_err else "#86efac"
        self.status_box.bgcolor = "#450a0a" if is_err else "#1e293b"
        self.page.update()

    def trigger_reload(self):
        with engine.state_lock:
            engine.current_version_token += 1

    async def _open_browser(self, e=None):
        await self.page.launch_url(f"http://127.0.0.1:{engine.PORT}/")

    def _refresh_all(self, status_msg=None):
        self.perm_banner.visible = not self._has_storage_access()
        self.site_manager.load_and_sync()
        self.srv_manager.load_and_sync()
        self.studio_manager.load_and_sync()
        s_act = f"#{self.site_manager.active_num}" if self.site_manager.active_num else "нет"
        srv_act = f"S-{self.srv_manager.active_num}" if self.srv_manager.active_num else "нет"
        st_act = f"v{self.studio_manager.active_num}" if self.studio_manager.active_num else "нет"
        self.header_info.value = f"🟢 Сайт: {s_act}  |  🟠 Сервер: {srv_act}  |  🟣 Студия: {st_act}"
        if self.nav_bar.selected_index == 1: self.tree_site.render_tree()
        elif self.nav_bar.selected_index == 2: self.tree_srv.render_tree()
        elif self.nav_bar.selected_index == 3: self.tree_studio.render_tree()
        if status_msg: self.set_status(status_msg, is_err=False)
        else: self.page.update()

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
        msg, is_err = validate_input_text(self, (self.code_input.value or "").strip())
        self.set_status(msg, is_err=is_err)

    def _on_inject_anchors(self, e):
        try:
            msg, err = run_inject_anchors(self)
            if err: self.set_status(err, is_err=True); return
            self.trigger_reload()
            self._refresh_all(msg)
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
            report, err = run_build_pipeline(self, raw_pasted)
            if err: self.set_status(err, is_err=True); return
            self.code_input.value = ""
            self.trigger_reload()
            self._refresh_all(report)
        except Exception as ex:
            self.set_status(f"❌ Ошибка сборки: {ex}", is_err=True)

def main(page: ft.Page):
    threading.Thread(target=engine.start_server, daemon=True).start()
    MobileStudioApp(page)

if __name__ == "__main__":
    ft.run(main)
