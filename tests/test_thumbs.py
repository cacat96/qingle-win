"""缩略图回归测试：HEIC/HEIF 必须由 Pillow 解码，Qt 自身不支持。

运行：python tests/test_thumbs.py
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap

app = QApplication.instance() or QApplication(sys.argv)

from PIL import Image, ImageDraw
import pillow_heif

pillow_heif.register_heif_opener()

from app.ui.common import PhotoGrid, _thumb_cache, decode_thumb, pixmap


def make_heic(path: str) -> None:
    im = Image.new("RGB", (320, 240), (40, 120, 200))
    d = ImageDraw.Draw(im)
    d.rectangle([50, 50, 270, 190], fill=(230, 90, 60))
    im.save(path)


def make_wide(path: str) -> None:
    im = Image.new("RGB", (600, 150), (30, 100, 180))
    d = ImageDraw.Draw(im)
    d.rectangle([250, 50, 350, 100], fill=(230, 90, 60))
    im.save(path)


def color_count(pm: QPixmap) -> int:
    img = pm.toImage()
    return len({
        img.pixelColor(x, y).name()
        for x in range(0, max(1, img.width()), max(1, img.width() // 10))
        for y in range(0, max(1, img.height()), max(1, img.height() // 10))
    })


def main():
    import tempfile
    d = tempfile.mkdtemp(prefix="thumb-test-")
    heic = os.path.join(d, "sample.heic")
    make_heic(heic)

    # 1. 根因复现：Qt 直接读 HEIC 必然失败
    assert QPixmap(heic).isNull(), "本机 Qt 竟然支持 HEIC，测试前提需更新"

    # 2. Pillow 解码路径可用（含 EXIF 方向）
    qimg = decode_thumb(heic, 138)
    assert qimg is not None and not qimg.isNull(), "HEIC 缩略图解码失败"
    assert qimg.width() <= 138 and qimg.height() <= 138

    # 3. 宽幅图必须裁成正方形（否则网格里只剩顶部一条，看起来像没显示）
    wide = os.path.join(d, "wide.jpg")
    make_wide(wide)
    qw = decode_thumb(wide, 138)
    assert qw is not None and qw.width() == 138 and qw.height() == 138, "宽幅图未裁剪成正方形"

    # 4. 同步接口（供 ReviewPage 等调用）
    pm = pixmap(heic, 138)
    assert not pm.isNull() and color_count(pm) > 1, "pixmap() 返回了灰色占位"

    # 5. 异步网格：图片最终必须出现在缓存里，且不是占位图
    paths = [heic] * 3
    items = [type("I", (), {"path": p, "tags": []})() for p in paths]
    grid = PhotoGrid(items, thumb_size=150)
    ts = grid.thumb_size - 12
    for _ in range(200):
        app.processEvents()
        if all((p, ts) in _thumb_cache for p in paths):
            break
        time.sleep(0.05)
    for p in paths:
        cached = _thumb_cache.get((p, ts))
        assert cached is not None, f"异步加载未完成: {p}"
        assert color_count(cached) > 1, f"异步加载返回占位图: {p}"
    grid.deleteLater()
    app.processEvents()
    print("缩略图测试全部通过（HEIC 解码 / 同步接口 / 异步网格）")


if __name__ == "__main__":
    main()
