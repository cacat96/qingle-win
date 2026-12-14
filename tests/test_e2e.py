"""端到端：扫描 → 特征 → 分组 → 结果。用测试图片目录验证。"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.data.settings import AppSettings
from app.data.store import AnalysisStore
from app.analysis.analyzer import Analyzer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(BASE, "tests", "sample")
DB = os.path.join(BASE, "tests", "e2e.db")


def main():
    if not os.path.isdir(SAMPLE):
        print("skip: no sample dir")
        return
    if os.path.exists(DB):
        os.remove(DB)
    settings = AppSettings(
        scan_dir=SAMPLE,
        recursive=True,
        include_video=False,
        face_enabled=False,
        aesthetic_enabled=False,
        ocr_enabled=False,
        similarity_percent=65,
        cross_time=False,
        max_workers=2,
    )
    store = AnalysisStore(DB)
    analyzer = Analyzer(settings, store)
    lib = analyzer.analyze(lambda p: print(f"  {p.phase}: {p.done}/{p.total}"))

    print(f"\n照片数: {len(lib.photos)}")
    print(f"相似组: {len(lib.groups)}")
    print(f"重复组: {len(lib.duplicates)}")
    print(f"废片: {len(lib.bad)}")
    print(f"场景: {len(lib.scenes)}")
    print(f"参数: {lib.params.label}")

    assert len(lib.photos) >= 6, "扫描数量不对"
    assert len(lib.groups) >= 1, "相似分组为空"
    assert any(len(g.members) >= 2 for g in lib.groups), "没有找到多张的相似组"
    print("\n端到端测试通过")
    store.close()


if __name__ == "__main__":
    main()
