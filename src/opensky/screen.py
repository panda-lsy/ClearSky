"""Screen capture and the mapping between screenshot pixels and real screen pixels.

The model always sees a downscaled screenshot. Every coordinate it returns is in
that image's pixel space, so we keep the scale and monitor offset to map back.
"""

from __future__ import annotations

import base64
import io
import sys
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw

JPEG_QUALITY = 70
VISIBLE = 24  # a pixel brighter or darker than this, 0..255, has changed


@dataclass
class Screenshot:
    image: Image.Image
    scale: float  # real pixels per image pixel
    left: int  # monitor origin in real pixels
    top: int

    @property
    def width(self) -> int:
        return self.image.width

    @property
    def height(self) -> int:
        return self.image.height

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        x = min(max(x, 0), self.width - 1)
        y = min(max(y, 0), self.height - 1)
        return self.left + round(x * self.scale), self.top + round(y * self.scale)

    def jpeg(self) -> bytes:
        """JPEG at quality 70: a third of the PNG's size and encoded in a tenth of the time, measured."""
        buf = io.BytesIO()
        self.image.convert("RGB").save(buf, "JPEG", quality=JPEG_QUALITY)
        return buf.getvalue()

    def data_url(self) -> str:
        return "data:image/jpeg;base64," + base64.b64encode(self.jpeg()).decode("ascii")


def changed_share(a: Image.Image, b: Image.Image) -> float:
    """The share of pixels, 0..1, that look different in two screenshots."""
    if a.size != b.size:
        return 1.0
    diff = ImageChops.difference(a.convert("L"), b.convert("L"))
    return diff.point(lambda v: 255 if v > VISIBLE else 0).histogram()[255] / (a.width * a.height)


def changed_bbox(before: Image.Image, after: Image.Image) -> tuple[int, int, int, int] | None:
    """Return the bounding box (x1, y1, x2, y2) in *after*'s pixel space where visible change occurred.

    Returns None when the two frames are visually identical.
    """
    if before.size != after.size:
        return (0, 0, after.width, after.height)
    diff = ImageChops.difference(before.convert("L"), after.convert("L"))
    mask = diff.point(lambda v: 255 if v > VISIBLE else 0)
    return mask.getbbox()


def crop_changed_region(
    before: Image.Image,
    after: Image.Image,
    *,
    margin: int = 24,
    min_size: int = 32,
    max_area_ratio: float = 0.55,
) -> tuple[Image.Image, tuple[int, int, int, int]] | None:
    """Return a zoomed crop of the localized screen change, or None if unchanged/full-screen."""
    box = changed_bbox(before, after)
    if box is None:
        return None
    x1, y1, x2, y2 = box
    if (x2 - x1) < min_size and (y2 - y1) < min_size:
        return None
    area_ratio = ((x2 - x1) * (y2 - y1)) / max(1, after.width * after.height)
    if area_ratio > max_area_ratio:
        return None
    cx1 = max(0, x1 - margin)
    cy1 = max(0, y1 - margin)
    cx2 = min(after.width, x2 + margin)
    cy2 = min(after.height, y2 + margin)
    return after.crop((cx1, cy1, cx2, cy2)), (cx1, cy1, cx2, cy2)


def data_url_for_image(image: Image.Image, *, max_width: int = 480, quality: int = 75) -> str:
    """Encode any PIL image as a compact JPEG data URL."""
    img = image.convert("RGB")
    if max_width > 0 and img.width > max_width:
        scale = img.width / max_width
        img = img.resize((max_width, max(1, round(img.height / scale))), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def enable_dpi_awareness() -> None:
    """Make Windows report physical pixels everywhere (capture, mouse, overlay)."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def fit(image: Image.Image, max_width: int, left: int = 0, top: int = 0) -> Screenshot:
    scale = 1.0
    if image.width > max_width:
        scale = image.width / max_width
        image = image.resize((max_width, round(image.height / scale)), Image.BILINEAR)
    return Screenshot(image=image, scale=scale, left=left, top=top)


def draw_grid(image: Image.Image, step: int = 100) -> Image.Image:
    """Overlay a faint labelled grid. Vision models place clicks far better with it."""
    img = image.convert("RGB").copy()
    draw = ImageDraw.Draw(img, "RGBA")
    for x in range(step, img.width, step):
        draw.line([(x, 0), (x, img.height)], fill=(255, 0, 80, 60), width=1)
        draw.text((x + 2, 2), str(x), fill=(255, 0, 80, 200))
    for y in range(step, img.height, step):
        draw.line([(0, y), (img.width, y)], fill=(255, 0, 80, 60), width=1)
        draw.text((2, y + 2), str(y), fill=(255, 0, 80, 200))
    return img


def list_monitors() -> list[dict[str, int | bool]]:
    """Return available display bounds from mss (index 0 = all monitors combined, 1 = primary)."""
    import mss

    factory = getattr(mss, "MSS", None) or mss.mss
    with factory() as sct:
        return [
            {
                "index": idx,
                "left": int(m["left"]),
                "top": int(m["top"]),
                "width": int(m["width"]),
                "height": int(m["height"]),
                "primary": idx == 1,
            }
            for idx, m in enumerate(sct.monitors)
        ]


def capture(max_width: int = 1280, grid: bool = True, monitor: int = 1) -> Screenshot:
    import mss

    factory = getattr(mss, "MSS", None) or mss.mss  # mss >= 10 renamed the class
    with factory() as sct:
        # monitors[0] is the union of all screens; [1] is the primary one.
        if monitor == 0:
            mon = sct.monitors[0]
        elif 1 <= monitor < len(sct.monitors):
            mon = sct.monitors[monitor]
        else:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(mon)
    image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    shot = fit(image, max_width, mon["left"], mon["top"])
    if grid:
        shot.image = draw_grid(shot.image)
    return shot
