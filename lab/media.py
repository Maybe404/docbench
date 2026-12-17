"""Bounded local previews. Never consume a thumbnail as a parser input."""

import warnings
from io import BytesIO
from math import isfinite

from PIL import Image, ImageOps

from .core import require

MAX_PIXELS = 40_000_000


def inspect(data, ext):
    if ext == "pdf":
        import pymupdf as mu

        require(data.startswith(b"%PDF-"), "不是 PDF 文件")
        with mu.open(stream=data, filetype="pdf") as doc:
            require(not doc.needs_pass and 1 <= len(doc) <= 2000, "文件已加密、为空或超过 2000 页")
            require(not doc.is_repaired, "PDF 需要修复，已停止导入；请核对原件")
            return len(doc)
    with Image.open(BytesIO(data)) as im:
        require(
            im.format == {"png": "PNG", "jpg": "JPEG"}[ext]
            and im.width * im.height <= MAX_PIXELS
            and not getattr(im, "is_animated", False),
            "图像类型、像素数或帧数不支持",
        )
        im.load()
    return 1


def as_rgb(im):
    if im.mode in ("RGBA", "LA", "P") or "transparency" in im.info:
        img = im.convert("RGBA")
        result = Image.new("RGB", img.size, "white")
        result.paste(img, mask=img.getchannel("A"))
        return result
    return im.convert("RGB")


def render(data, ext, num, dpi=144, preview=False, renderer="mupdf"):
    """1-based. Model inputs reject oversize pages instead of silently downscaling."""
    require(1 <= num <= 2000 and 48 <= dpi <= 400, "页码或 DPI 越界")
    if ext != "pdf":
        require(num == 1, "图片只有一页")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as im:
                require(
                    im.width * im.height <= (150000000 if preview else MAX_PIXELS),
                    "图片过大，拒绝自动降采样",
                )
                if preview:
                    im.thumbnail((int(11 * dpi), int(14 * dpi)))
                out = as_rgb(ImageOps.exif_transpose(im))
    else:

        def scale(w, h):
            require(0 < w < 1e6 and 0 < h < 1e6 and isfinite(w * h), "异常页面大小")
            s = dpi / 72
            if preview:
                s = min(s, 6500 / max(w, h), ((MAX_PIXELS - 30000) / (w * h)) ** 0.5)
            require(
                s > 0 and max(w, h) * s < 20000 and (int(w * s) + 2) * (int(h * s) + 2) <= MAX_PIXELS,
                "渲染尺寸超过安全上限，请降低 DPI",
            )
            return s

        if renderer == "pdfium":
            import pypdfium2 as pdfium

            doc = pdfium.PdfDocument(data)
            try:
                require(num <= len(doc), "页码越界")
                p = doc[num - 1]
                bitmap = p.render(scale=scale(*p.get_size()))
                out = bitmap.to_pil().convert("RGB")
                bitmap.close()
            finally:
                doc.close()
        else:
            import pymupdf as mu

            with mu.open(stream=data, filetype="pdf") as doc:
                require(num <= len(doc), "页码越界")
                p = doc[num - 1]
                s = scale(p.rect.width, p.rect.height)
                pix = p.get_pixmap(matrix=mu.Matrix(s, s), alpha=False)
                out = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    buf = BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()
