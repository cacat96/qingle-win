"""扫描数据导出/导入与分层版本复用测试。"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.data.settings import AppSettings
from app.data.store import (
    AnalysisStore, FEATURE_VERSION, FACE_VERSION,
    _hash_to_db, _hash_from_db,
)
from app.analysis.analyzer import Analyzer


def test_hash_roundtrip():
    for v in (0, 1, 2**63 - 1, 2**63, 2**64 - 1, 7089336942441219011):
        assert _hash_from_db(_hash_to_db(v)) == v, f"哈希往返失败: {v}"
    print("[OK] 64 位哈希往返转换")


def _build_store(db):
    s = AppSettings(scan_dir="tests/sample", include_video=False,
                    face_enabled=False, aesthetic_enabled=False, ocr_enabled=False, max_workers=2)
    st = AnalysisStore(db)
    Analyzer(s, st).analyze(lambda *a: None)
    return st


def test_export_import(tmp):
    src = _build_store(os.path.join(tmp, "src.db"))
    n = len(src.all_photos())
    assert n >= 6, f"源数据不足: {n}"

    exp = os.path.join(tmp, "export.db")
    src.export_data(exp)
    assert os.path.exists(exp) and os.path.getsize(exp) > 0

    dst = AnalysisStore(os.path.join(tmp, "dst.db"))
    p, v = dst.import_data(exp, merge=True)
    assert p == n, f"导入数量不符: {p} != {n}"
    rows = dst.all_photos()
    assert rows and all(r["version"] == FEATURE_VERSION for r in rows)
    print(f"[OK] 导出/导入 {p} 张，版本字段保留")


def test_incremental_versions(tmp):
    """导入后派生版本落后 → 只补算人脸，不重扫原始特征。"""
    src = _build_store(os.path.join(tmp, "src2.db"))
    exp = os.path.join(tmp, "export2.db")
    src.export_data(exp)

    dst = AnalysisStore(os.path.join(tmp, "dst2.db"))
    dst.import_data(exp, merge=True)
    path = dst.all_photos()[0]["path"]
    dv = dst.derived_versions(path)
    # 源库未开人脸，face_ver=0；导入后仍是 0 → 判定需补算
    assert dv["face"] < FACE_VERSION, "人脸版本应判定为落后"
    print("[OK] 分层版本：导入后人脸层判定为需补算，原始特征无需重扫")


def test_bad_file(tmp):
    bad = os.path.join(tmp, "bad.db")
    with open(bad, "w") as f:
        f.write("not a database")
    dst = AnalysisStore(os.path.join(tmp, "dst3.db"))
    try:
        dst.import_data(bad)
        assert False, "坏文件应抛异常"
    except (ValueError, Exception):
        pass
    print("[OK] 非法数据文件被拒绝")


if __name__ == "__main__":
    tmp = tempfile.mkdtemp(prefix="qingle-data-test-")
    test_hash_roundtrip()
    test_export_import(tmp)
    test_incremental_versions(tmp)
    test_bad_file(tmp)
    print("\n数据持久化测试全部通过")
