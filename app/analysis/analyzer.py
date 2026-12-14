"""分析编排：扫描 → 特征 → 人脸/美感/OCR → 构建 Library。"""
from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from ..core.grouping import BadShotRules, GroupParams, Grouper, Ranker, Similarity
from ..core.models import PhotoInfo, VideoInfo, VideoFeatures, FaceInfo
from ..core.scenes import SceneDetector
from ..core.screen_text import classify, signature, split_sessions
from ..core import videos as video_rules
from ..data.scanner import MediaFile, scan
from ..data.settings import AppSettings
from ..data.store import AnalysisStore
from . import aesthetic, faces, text
from .features import image_features, read_exif_gps, read_exif_time


@dataclass
class Progress:
    phase: str = ""
    done: int = 0
    total: int = 0
    message: str = ""

    @property
    def fraction(self) -> float:
        return self.done / self.total if self.total else 0.0


@dataclass
class Library:
    photos: list[PhotoInfo] = field(default_factory=list)
    groups: list = field(default_factory=list)
    duplicates: list[list[PhotoInfo]] = field(default_factory=list)
    faceless: list[PhotoInfo] = field(default_factory=list)
    scenes: list = field(default_factory=list)
    bad: list[tuple[PhotoInfo, list[str]]] = field(default_factory=list)
    shot_kinds: dict[int, str] = field(default_factory=dict)
    ocr_texts: dict[int, str] = field(default_factory=dict)
    sessions: list = field(default_factory=list)
    videos: list[VideoInfo] = field(default_factory=list)
    video_suggest: list = field(default_factory=list)
    compressible: list = field(default_factory=list)
    video_scenes: list = field(default_factory=list)
    aesthetic_ranking: list[PhotoInfo] = field(default_factory=list)
    params: GroupParams | None = None
    settings: AppSettings | None = None

    @property
    def photo_bytes(self) -> int:
        return sum(p.size for p in self.photos)


class Analyzer:
    def __init__(self, settings: AppSettings, store: AnalysisStore):
        self.settings = settings
        self.store = store
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def scan_files(self) -> list[MediaFile]:
        return scan(
            self.settings.scan_dir,
            recursive=self.settings.recursive,
            include_video=self.settings.include_video,
        )

    def analyze(self, progress_cb=None) -> Library:
        def emit(phase, done, total, msg=""):
            if progress_cb:
                progress_cb(Progress(phase, done, total, msg))

        files = self.scan_files()
        all_paths = {f.path for f in files}
        self.store.prune(all_paths)
        images = [f for f in files if not f.is_video]
        videos = [f for f in files if f.is_video]

        # 阶段 1：特征
        todo = [f for f in images if not self.store.is_fresh(f.path, f.size, f.modified)]
        base = len(images) - len(todo)
        emit("正在分析照片特征", base, len(images))
        self._parallel(todo, self._analyze_features, lambda n: emit("正在分析照片特征", base + n, len(images)),
                       self.settings.max_workers)

        # 阶段 2：人脸 + 美感 + OCR（只处理被分组/场景/截图需要的）
        rows = self.store.all_photos()
        by_path = {r["path"]: r for r in rows}
        need_face, need_aes, need_ocr = [], [], []
        from ..data.store import FACE_VERSION, AESTHETIC_VERSION, OCR_VERSION
        for f in images:
            row = by_path.get(f.path)
            if not row:
                continue
            dv = self.store.derived_versions(f.path)
            if f.is_screenshot:
                if self.settings.ocr_enabled and (not row.get("ocr_text") or dv["ocr"] < OCR_VERSION):
                    need_ocr.append(f)
                continue
            if self.settings.face_enabled and (row.get("face_count") is None or dv["face"] < FACE_VERSION):
                need_face.append(f)
            if self.settings.aesthetic_enabled and (row.get("aesthetic") is None or dv["aes"] < AESTHETIC_VERSION):
                need_aes.append(f)
        total2 = len(need_face) + len(need_aes) + len(need_ocr)
        done2 = 0
        emit("正在识别人脸、美感与文字", done2, total2)
        if need_face:
            def do_face(f):
                fi = faces.detect(f.path)
                if fi is None:
                    return
                self.store.update_photo(f.path, face_count=fi.count,
                                        eyes_open=fi.min_eyes_open, smile=fi.avg_smile, face_ver=FACE_VERSION)
            done2 = self._parallel(need_face, do_face,
                                   lambda n: emit("正在识别人脸", done2 + n, total2), self.settings.max_workers)
        if need_aes:
            def do_aes(f):
                val = aesthetic.score(f.path)
                self.store.update_photo(f.path, aesthetic=val if val else -1.0, aes_ver=AESTHETIC_VERSION)
            done2 += self._parallel(need_aes, do_aes,
                                    lambda n: emit("正在评估美感", done2 + n, total2), self.settings.max_workers)
        if need_ocr:
            def do_ocr(f):
                txt, codes, layout = text.recognize(f.path)
                kind = classify(txt, codes, layout, name=f.name) if txt else None
                from ..core.screen_text import mask_numbers
                self.store.update_photo(f.path, ocr_text=mask_numbers(txt) if txt else "",
                                        shot_kind=kind,
                                        text_sig=__import__("json").dumps(signature(txt)) if txt else None,
                                        ocr_ver=OCR_VERSION)
            done2 += self._parallel(need_ocr, do_ocr,
                                    lambda n: emit("正在识别截图文字", done2 + n, total2), self.settings.max_workers)

        # 阶段 3：视频
        if self.settings.include_video and videos:
            vtodo = [f for f in videos if not self.store.is_video_fresh(f.path, f.size, f.modified)]
            emit("正在分析视频", 0, len(videos))
            def do_video(f):
                vf = video_rules.extract_features(f.path)
                if vf is not None:
                    self.store.put_video(f.path, f.size, f.modified, video_rules.probe(f.path)[0], vf)
            self._parallel(vtodo, do_video, lambda n: emit("正在分析视频", n, len(vtodo)), 2)

        emit("正在整理结果", 1, 1)
        return self.build_library(files)

    def _parallel(self, items, fn, progress_cb=None, workers=4):
        done = 0
        if not items:
            return 0
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futures = {ex.submit(fn, item): item for item in items}
            for fut in as_completed(futures):
                done += 1
                try:
                    fut.result()
                except Exception:
                    pass
                if progress_cb and done % max(1, len(items) // 20) == 0:
                    progress_cb(done)
        if progress_cb:
            progress_cb(len(items))
        return done

    def _analyze_features(self, f: MediaFile):
        feat = image_features(f.path)
        if feat is None:
            return
        time_ms = f.modified * 1000
        lat = lng = float("nan")
        if self.settings.exif_time:
            t = read_exif_time(f.path)
            if t:
                time_ms = t
            lat, lng = read_exif_gps(f.path)
        self.store.put_photo(f.path, f.size, f.modified, feat,
                             time_ms=time_ms, lat=lat, lng=lng)

    def build_library(self, files: list[MediaFile]) -> Library:
        lib = Library(settings=self.settings)
        params = GroupParams.for_percent(
            self.settings.similarity_percent, self.settings.gap_sec,
            self.settings.keep_per_group, cross_time=self.settings.cross_time,
        )
        lib.params = params

        rows = self.store.all_photos()
        path_to_file = {f.path: f for f in files if not f.is_video}
        text_sigs: dict[int, list[int]] = {}
        import json
        for r in rows:
            f = path_to_file.get(r["path"])
            if not f or (not r["dhash"] and r["dhash"] != 0):
                continue
            from ..core.models import ImageFeatures
            from ..data.store import _hash_from_db
            feat = ImageFeatures(
                dhash=_hash_from_db(r["dhash"]), vhash=_hash_from_db(r["vhash"]), color=r["color"],
                sharpness=r["sharpness"], global_sharpness=r["global_sharpness"],
                mean=r["mean"], std=r["std"], dark_frac=r["dark_frac"],
                bright_frac=r["bright_frac"], p95=r["p95"],
                peak_sharpness=r["peak_sharpness"], focus_ratio=r["focus_ratio"],
                anisotropy=r["anisotropy"],
            )
            fi = None
            if r.get("face_count") is not None:
                fi = FaceInfo(r["face_count"], r.get("eyes_open") if r.get("eyes_open") is not None else -1,
                              r.get("smile") if r.get("smile") is not None else -1)
            sig = json.loads(r["text_sig"]) if r.get("text_sig") else None
            if sig:
                text_sigs[f.id] = sig
            lat = r.get("lat") if r.get("lat") is not None else float("nan")
            lng = r.get("lng") if r.get("lng") is not None else float("nan")
            p = PhotoInfo(
                id=f.id, path=f.path, time_ms=r.get("time_ms") or f.modified * 1000,
                width=0, height=0, size=f.size, favorite=False, features=feat,
                faces=fi, aesthetic=r.get("aesthetic") if r.get("aesthetic") and r["aesthetic"] > 0 else None,
                text_sig=sig, lat=lat, lng=lng, mime=f.mime, name=f.name,
                rel_path=f.rel_path, is_screenshot=f.is_screenshot,
                is_camera=f.is_camera, source=f.source, modified=f.modified,
            )
            lib.photos.append(p)
            if r.get("ocr_text"):
                lib.ocr_texts[f.id] = r["ocr_text"]
            if r.get("shot_kind"):
                lib.shot_kinds[f.id] = r["shot_kind"]

        eligible = [p for p in lib.photos if not p.is_screenshot and
                    not BadShotRules.excluded_from_grouping(p.features)]

        # 相似分组
        raw_groups = Grouper.group(eligible, params, text_sigs)
        reviews = self.store.get_reviews()
        for g in raw_groups:
            ranked = Ranker.rank(g, params.keep_count)
            for rp in ranked.members:
                if rp.photo.path in reviews:
                    rp.keep = reviews[rp.photo.path]
            lib.groups.append(ranked)

        # 重复图片
        lib.duplicates = Grouper.find_duplicates(eligible)
        # 无人脸：基于全部照片（废片也可能无人脸），但排除截图
        lib.faceless = Grouper.find_faceless([p for p in lib.photos if not p.is_screenshot])

        # 废片
        for p in lib.photos:
            if p.is_screenshot:
                continue
            reasons = BadShotRules.reasons(p.features, self.settings.blur_sensitivity)
            if reasons:
                lib.bad.append((p, reasons))

        # 场景精选
        scenes = SceneDetector.segment(eligible)
        for members in scenes:
            sc = SceneDetector.build(members)
            if sc:
                lib.scenes.append(sc)

        # 截图会话
        shots = [(p.id, p.time_ms, 100, 100) for p in lib.photos if p.is_screenshot]
        lib.sessions = split_sessions(shots)

        # 美感排行
        lib.aesthetic_ranking = sorted(
            [p for p in lib.photos if p.aesthetic_known],
            key=lambda p: p.aesthetic or 0,
        )

        # 视频
        self._build_videos(lib, [f for f in files if f.is_video])
        return lib

    def _build_videos(self, lib: Library, files: list[MediaFile]):
        path_to_file = {f.path: f for f in files}
        for r in self.store.all_videos():
            f = path_to_file.get(r["path"])
            if not f:
                continue
            import json
            vf = VideoFeatures(
                frames=r["frames"], dark_frames=r["dark_frames"],
                plain_frames=r["plain_frames"], blurry_frames=r["blurry_frames"],
                hashes=json.loads(r["hashes"]) if r["hashes"] else [],
                color=r["color"],
            )
            v = VideoInfo(
                id=f.id, time_ms=f.modified * 1000, duration_ms=r.get("duration_ms") or 0,
                size=f.size, width=0, height=0, camera=f.is_camera, favorite=False,
                f=vf, path=f.path, name=f.name,
            )
            lib.videos.append(v)
            reasons = video_rules.reasons(v)
            if reasons:
                lib.video_suggest.append((v, reasons))
            if r["duration_ms"] < 3000:
                lib.video_suggest.append((v, [video_rules.VideoReason.SHORT]))
            est = video_rules.estimate_size(v.duration_ms, 0, video_rules.target_bitrate(False, 30))
            if video_rules.worth_compressing(v.size, est):
                lib.compressible.append((v, est))

        dup = video_rules.duplicates(lib.videos)
        for vid, keep_id in dup.items():
            v = next((x for x in lib.videos if x.id == vid), None)
            if v:
                lib.video_suggest.append((v, [video_rules.VideoReason.DUPLICATE]))
        for group in video_rules.takes(lib.videos):
            lib.video_suggest.append((group, [video_rules.VideoReason.TAKES]))
        for members in video_rules.scene_segment(lib.videos):
            sc = video_rules.scene_build(members)
            if sc:
                lib.video_scenes.append(sc)
