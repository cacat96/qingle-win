"""SQLite 缓存：分析结果持久化，下次只分析新增/变更的文件。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any

from .settings import SETTINGS_FILE

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cache.db")
# 分层版本：原始特征（指纹/颜色/清晰度）稳定不变；派生分析（人脸/美感/OCR）各自独立。
# 升级只让变化的那一层失效，避免任何改动都全量重扫。
FEATURE_VERSION = 6   # 原始特征层
FACE_VERSION = 2      # YuNet
AESTHETIC_VERSION = 1
OCR_VERSION = 1
DATA_FORMAT = 1       # 导出数据文件格式版本

_U64 = 1 << 64
_S63 = 1 << 63


def _hash_to_db(v: int) -> int:
    """64 位无符号哈希 → SQLite 有符号 INTEGER。"""
    v &= _U64 - 1
    return v - _U64 if v >= _S63 else v


def _hash_from_db(v: int) -> int:
    return v & (_U64 - 1)


class AnalysisStore:
    def __init__(self, path: str = DB_PATH):
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._write_lock = threading.RLock()
        self._init()

    def _init(self):
        c = self.conn
        c.executescript("""
        CREATE TABLE IF NOT EXISTS photos (
            path TEXT PRIMARY KEY,
            size INTEGER, modified INTEGER,
            version INTEGER,
            dhash INTEGER, vhash INTEGER, color BLOB,
            sharpness REAL, global_sharpness REAL,
            mean REAL, std REAL, dark_frac REAL, bright_frac REAL, p95 REAL,
            peak_sharpness REAL, focus_ratio REAL, anisotropy REAL,
            face_count INTEGER, eyes_open REAL, smile REAL,
            aesthetic REAL,
            text_sig TEXT, ocr_text TEXT, shot_kind TEXT,
            lat REAL, lng REAL, time_ms INTEGER
        );
        CREATE TABLE IF NOT EXISTS videos (
            path TEXT PRIMARY KEY,
            size INTEGER, modified INTEGER, duration_ms INTEGER,
            frames INTEGER, dark_frames INTEGER, plain_frames INTEGER, blurry_frames INTEGER,
            hashes TEXT, color BLOB, aesthetic REAL
        );
        CREATE TABLE IF NOT EXISTS trash (
            path TEXT PRIMARY KEY,
            original TEXT, deleted_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS reviews (
            path TEXT PRIMARY KEY, kept INTEGER
        );
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY, value TEXT
        );
        """)
        # 分层版本列（兼容旧库）：派生分析各自记录算法版本
        cols = {r[1] for r in c.execute("PRAGMA table_info(photos)")}
        for col in ("face_ver", "aes_ver", "ocr_ver"):
            if col not in cols:
                c.execute(f"ALTER TABLE photos ADD COLUMN {col} INTEGER DEFAULT 0")
        c.commit()

    # ---------- 照片 ----------
    def get_photo(self, path: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM photos WHERE path=?", (path,)).fetchone()
        return dict(row) if row else None

    def is_fresh(self, path: str, size: int, modified: int) -> bool:
        row = self.conn.execute(
            "SELECT size,modified,version FROM photos WHERE path=?", (path,)
        ).fetchone()
        return bool(row and row["size"] == size and row["modified"] == modified and row["version"] == FEATURE_VERSION)

    def put_photo(self, path: str, size: int, modified: int, features, *,
                  faces=None, aesthetic=None, text_sig=None, ocr_text=None,
                  shot_kind=None, lat=float("nan"), lng=float("nan"), time_ms=0,
                  face_ver=0, aes_ver=0, ocr_ver=0):
        f = features
        values = (
            path, size, modified, FEATURE_VERSION,
            _hash_to_db(f.dhash), _hash_to_db(f.vhash), f.color,
            f.sharpness, f.global_sharpness, f.mean, f.std, f.dark_frac, f.bright_frac, f.p95,
            f.peak_sharpness, f.focus_ratio, f.anisotropy,
            faces.count if faces else (0 if faces is not None else None),
            faces.min_eyes_open if faces else None,
            faces.avg_smile if faces else None,
            aesthetic,
            json.dumps(text_sig) if text_sig is not None else None,
            ocr_text, shot_kind,
            lat, lng, time_ms,
            face_ver, aes_ver, ocr_ver,
        )
        with self._write_lock:
            self.conn.execute("""
                INSERT OR REPLACE INTO photos VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, values)
            self.conn.commit()

    def derived_versions(self, path: str) -> dict[str, int]:
        row = self.conn.execute(
            "SELECT face_ver,aes_ver,ocr_ver FROM photos WHERE path=?", (path,)
        ).fetchone()
        if not row:
            return {"face": 0, "aes": 0, "ocr": 0}
        return {"face": row["face_ver"] or 0, "aes": row["aes_ver"] or 0, "ocr": row["ocr_ver"] or 0}

    def update_photo(self, path: str, **kwargs):
        if not kwargs:
            return
        sets = ",".join(f"{k}=?" for k in kwargs)
        with self._write_lock:
            self.conn.execute(f"UPDATE photos SET {sets} WHERE path=?", (*kwargs.values(), path))
            self.conn.commit()

    def all_photos(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM photos")]

    # ---------- 视频 ----------
    def is_video_fresh(self, path: str, size: int, modified: int) -> bool:
        row = self.conn.execute(
            "SELECT size,modified FROM videos WHERE path=?", (path,)
        ).fetchone()
        return bool(row and row["size"] == size and row["modified"] == modified)

    def put_video(self, path: str, size: int, modified: int, duration_ms: int, vf):
        self.conn.execute("INSERT OR REPLACE INTO videos VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            path, size, modified, duration_ms,
            vf.frames, vf.dark_frames, vf.plain_frames, vf.blurry_frames,
            json.dumps(vf.hashes), vf.color, vf.aesthetic,
        ))
        self.conn.commit()

    def all_videos(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM videos")]

    # ---------- 回收站 ----------
    def add_trash(self, original: str, trashed: str):
        import time
        self.conn.execute("INSERT OR REPLACE INTO trash VALUES (?,?,?)", (trashed, original, int(time.time())))
        self.conn.commit()

    def remove_trash(self, trashed: str):
        self.conn.execute("DELETE FROM trash WHERE path=?", (trashed,))
        self.conn.commit()

    def all_trash(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM trash ORDER BY deleted_at DESC")]

    # ---------- 用户选择 ----------
    def set_review(self, path: str, kept: bool):
        self.conn.execute("INSERT OR REPLACE INTO reviews VALUES (?,?)", (path, int(kept)))
        self.conn.commit()

    def get_reviews(self) -> dict[str, bool]:
        return {r["path"]: bool(r["kept"]) for r in self.conn.execute("SELECT * FROM reviews")}

    def prune(self, existing: set[str]):
        for table in ("photos", "videos"):
            paths = [r[0] for r in self.conn.execute(f"SELECT path FROM {table}")]
            for p in paths:
                if p not in existing:
                    self.conn.execute(f"DELETE FROM {table} WHERE path=?", (p,))
        self.conn.commit()

    # ---------- 数据导出 / 导入（跨版本复用扫描结果）----------
    def export_data(self, path: str) -> tuple[int, int]:
        """把当前分析结果导出为独立 SQLite 文件。返回 (照片数, 视频数)。"""
        import shutil
        # 先落盘所有 WAL
        self.conn.commit()
        tmp = path + ".tmp"
        if os.path.abspath(tmp) == os.path.abspath(self.path):
            raise ValueError("导出路径不能覆盖当前缓存数据库")
        dst = sqlite3.connect(tmp)
        try:
            self.conn.backup(dst)
            dst.execute(
                "CREATE TABLE IF NOT EXISTS export_meta (key TEXT PRIMARY KEY, value TEXT)"
            )
            meta = {
                "data_format": str(DATA_FORMAT),
                "feature_version": str(FEATURE_VERSION),
                "face_version": str(FACE_VERSION),
                "aesthetic_version": str(AESTHETIC_VERSION),
                "ocr_version": str(OCR_VERSION),
                "exported_at": str(int(__import__("time").time())),
            }
            for k, v in meta.items():
                dst.execute("INSERT OR REPLACE INTO export_meta VALUES (?,?)", (k, v))
            dst.commit()
            photos = dst.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
            videos = dst.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        finally:
            dst.close()
        if os.path.exists(path):
            os.remove(path)
        os.rename(tmp, path)
        return photos, videos

    def import_data(self, path: str, merge: bool = True) -> tuple[int, int]:
        """从导出的 SQLite 文件导入结果。merge=True 合并（同路径以导入为准），
        merge=False 清空当前 photos/videos 后导入。返回 (照片数, 视频数)。
        版本字段一并导入，派生分析按各自版本决定是否需要补算，不强制全量重扫。
        """
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        if os.path.abspath(path) == os.path.abspath(self.path):
            raise ValueError("导入文件不能是当前缓存数据库")
        with sqlite3.connect(path) as src:
            tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "photos" not in tables:
                raise ValueError("不是有效的扫描数据文件（缺少 photos 表）")
            src_cols = {
                t: [r[1] for r in src.execute(f"PRAGMA table_info({t})")]
                for t in ("photos", "videos", "reviews", "trash") if t in tables
            }
            fmt = "0"
            if "export_meta" in tables:
                r = src.execute("SELECT value FROM export_meta WHERE key='data_format'").fetchone()
                if r:
                    fmt = str(r[0])
            if int(fmt or 0) > DATA_FORMAT:
                raise ValueError(f"数据文件格式版本 {fmt} 高于当前支持的 {DATA_FORMAT}，请升级软件")

        self.conn.execute("ATTACH DATABASE ? AS imp", (path,))
        try:
            if not merge:
                self.conn.execute("DELETE FROM photos")
                self.conn.execute("DELETE FROM videos")
            for table, sc in src_cols.items():
                dst_cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                cols = [c for c in sc if c in dst_cols]
                if not cols:
                    continue
                clist = ",".join(cols)
                self.conn.execute(
                    f"INSERT OR REPLACE INTO {table} ({clist}) SELECT {clist} FROM imp.{table}"
                )
            self.conn.commit()
            photos = self.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
            videos = self.conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        finally:
            self.conn.execute("DETACH DATABASE imp")
        return photos, videos

    def data_stats(self) -> dict[str, int]:
        out = {}
        for t in ("photos", "videos", "reviews", "trash"):
            try:
                out[t] = self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            except sqlite3.Error:
                out[t] = 0
        return out

    def close(self):
        self.conn.close()
