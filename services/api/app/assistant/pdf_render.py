"""把 PDF 的某一页渲染成 PNG，供 OCR 使用。

为什么单独一层：渲染依赖 PyMuPDF（``pymupdf``，纯 wheel、自带 MuPDF），而 ``pypdf``
只能抽文本层。把 import 关在这个模块里，**没装也不影响其它功能**——扫描件会退回
「请把页面另存为图片上传」的明确提示，而不是 500。
"""

from __future__ import annotations


class RendererUnavailable(Exception):
    """当前环境没有 PDF 渲染组件（未安装 ``pymupdf``）。"""


#: 渲染分辨率：150 dpi 对扫描件足够，单页 PNG 通常 300 KB–1 MB，远低于 10 MB 的编码上限。
DEFAULT_DPI = 150


def render_page_png(raw: bytes, page_index: int, *, dpi: int = DEFAULT_DPI) -> bytes:
    """渲染第 ``page_index``（从 0 起）页；没有渲染组件时抛 ``RendererUnavailable``。"""

    try:
        import pymupdf  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        raise RendererUnavailable("pymupdf") from None

    with pymupdf.open(stream=raw, filetype="pdf") as document:
        page = document.load_page(page_index)
        pixmap = page.get_pixmap(dpi=dpi)
        return pixmap.tobytes("png")


def renderer_available() -> bool:
    try:
        import pymupdf  # noqa: F401  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        return False
    return True
