import os
import re
import json

class IterationManager:
    def __init__(self, root_dir, db_file, target_file, ext, start_num, flat_mode=False):
        self.root_dir = root_dir
        self.db_file = db_file
        self.target_file = target_file
        self.ext = ext
        self.start_num = start_num
        self.flat_mode = flat_mode
        self.nodes = {}
        self.active_num = None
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
                    self.nodes = data.get("nodes", {})
                    self.active_num = data.get("active_num")
            except Exception:
                self.nodes = {}
        disk_files = {}
        try:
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
        except PermissionError:
            return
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
        try:
            if not self.nodes and os.path.exists(self.target_file):
                with open(self.target_file, "r", encoding="utf-8") as f:
                    content = f.read()
                self.create_iteration(content, parent=None, note="базовая", write_target=False)
            elif self.nodes and (not self.active_num or str(self.active_num) not in self.nodes):
                self.active_num = max(int(k) for k in self.nodes.keys())
        except PermissionError:
            return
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
