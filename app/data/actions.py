"""文件操作：另存到新文件夹、删除到回收站、彻底删除、恢复。
删除默认走 Windows 回收站（send2trash），可恢复。
"""
from __future__ import annotations

import os
import shutil
import time

from .store import AnalysisStore


class FileActions:
    def __init__(self, store: AnalysisStore):
        self.store = store

    def save_as(self, paths: list[str], target_dir: str, mode: str = "copy") -> tuple[int, str]:
        """另存到新文件夹。mode=copy 复制 / move 移动。"""
        if not target_dir:
            return 0, "未指定目标文件夹"
        try:
            os.makedirs(target_dir, exist_ok=True)
        except OSError as e:
            return 0, f"无法创建目标文件夹：{e}"

        saved = 0
        for path in paths:
            if not os.path.exists(path):
                continue
            name = os.path.basename(path)
            dest = os.path.join(target_dir, name)
            # 重名自动加序号
            stem, ext = os.path.splitext(name)
            n = 1
            while os.path.exists(dest):
                dest = os.path.join(target_dir, f"{stem}_{n}{ext}")
                n += 1
            try:
                if mode == "move":
                    shutil.move(path, dest)
                else:
                    shutil.copy2(path, dest)
                saved += 1
            except OSError:
                continue
        return saved, f"已{'移动' if mode == 'move' else '复制'} {saved} 个文件到 {target_dir}"

    def delete(self, paths: list[str], use_trash: bool = True) -> tuple[int, int, str]:
        """删除。返回 (成功数, 字节数, 说明)。"""
        ok, freed = 0, 0
        for path in paths:
            if not os.path.isfile(path):
                continue
            try:
                size = os.path.getsize(path)
                if use_trash:
                    try:
                        from send2trash import send2trash
                        send2trash(path)
                    except Exception:
                        # 回收站不可用时，移到应用内的回收站目录
                        self._app_trash(path)
                    self.store.add_trash(path, path)
                else:
                    os.remove(path)
                ok += 1
                freed += size
            except OSError:
                continue
        mode = "回收站（可恢复）" if use_trash else "彻底删除（不可恢复）"
        return ok, freed, f"已{mode} {ok} 个文件，释放 {_fmt_size(freed)}"

    def _app_trash(self, path: str) -> str:
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".trash")
        os.makedirs(root, exist_ok=True)
        name = f"{int(time.time())}_{os.path.basename(path)}"
        dest = os.path.join(root, name)
        shutil.move(path, dest)
        return dest

    def restore(self, trashed_path: str) -> tuple[bool, str]:
        row = self.store.conn.execute("SELECT original FROM trash WHERE path=?", (trashed_path,)).fetchone()
        if not row:
            return False, "找不到回收记录"
        original = row["original"]

        # send2trash 移动的文件：尝试从系统回收站无法直接定位，这里只处理应用内回收站
        app_trash = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".trash")
        candidates = [trashed_path]
        if os.path.basename(trashed_path) not in os.listdir(app_trash) if os.path.isdir(app_trash) else True:
            candidates.append(os.path.join(app_trash, os.path.basename(trashed_path)))
        for src in candidates:
            if os.path.isfile(src):
                os.makedirs(os.path.dirname(original), exist_ok=True)
                shutil.move(src, original)
                self.store.remove_trash(trashed_path)
                return True, f"已恢复到 {original}"
        return False, "文件已不在回收站中（可能已被系统清空）"

    def empty_trash_records(self):
        self.store.conn.execute("DELETE FROM trash")
        self.store.conn.commit()


def _fmt_size(n: int) -> str:
    for unit in ["B", "KB", "MB", "GB"]:
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} TB"
