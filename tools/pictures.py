"""A simple picture for a post: the headline and the business name, drawn on a
dark background. For a picture built from the business's own photos, or for a
video, the site has the Autopilot page."""
from __future__ import annotations

import io
import logging
import os
import re
import unicodedata
import uuid
from itertools import groupby
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from tools import media_store

logger = logging.getLogger(__name__)

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "/tmp/ai-agent-uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

_SIZES = {
    "linkedin": (1200, 627),
    "facebook": (1200, 630),
    "instagram": (1080, 1080),
}

# The fallback font of the drawing library has no Hebrew: every letter comes
# out as an empty box. The Dockerfile installs DejaVu for this.
_FONTS = {
    "bold": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ),
    "regular": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ),
}

# What the font can draw: Hebrew, plain Latin with accents, common punctuation.
# An allow-list, because listing the emoji to remove always missed some.
_UNDRAWABLE = re.compile(r"[^\u0590-\u05FF\u0020-\u007E\u00A1-\u017F\u2013\u2014\u2018-\u201D\u2026\u20AA\u20AC]")


# ── Right-to-left text ──────────────────────────────────────────────────────
# The library is told to draw characters one after another, left to right, and
# the order is decided here, by the rules browsers follow: Hebrew runs from the
# right, while a phrase in English and a number keep their own order. Without
# this a picture once went live on a real Page with its Hebrew reversed.

_MIRRORED = {"(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{", "<": ">", ">": "<"}
_SETTLED = ("L", "R", "EN", "AN")


def is_rtl(text: str) -> bool:
    return any("\u0590" <= ch <= "\u08ff" for ch in str(text or ""))


def _directions(text: str) -> list[str]:
    """For each character: L or a number keeps its order, R is read from the right."""
    kinds = ["R" if k == "AL" else k or "ON" for k in map(unicodedata.bidirectional, text)]
    size = len(kinds)
    for i in range(size):
        if kinds[i] == "NSM":  # a vowel mark belongs to its letter
            kinds[i] = kinds[i - 1] if i else "R"
    for i in range(1, size - 1):  # 19:00, 3.5, 01/02
        if kinds[i] in ("ES", "CS") and kinds[i - 1] == kinds[i + 1] == "EN":
            kinds[i] = "EN"

    def stretch(i: int, inside) -> int:
        while i < size and inside(kinds[i]):
            i += 1
        return i

    i = 0
    while i < size:  # 50%, ₪50
        j = stretch(i, lambda k: k == "ET")
        if j > i and "EN" in (kinds[i - 1] if i else "", kinds[j] if j < size else ""):
            kinds[i:j] = ["EN"] * (j - i)
        i = max(j, i + 1)
    strong = "R"
    for i in range(size):  # a number inside an English phrase is part of it
        if kinds[i] in ("L", "R"):
            strong = kinds[i]
        elif kinds[i] == "EN" and strong == "L":
            kinds[i] = "L"
    i = 0
    while i < size:  # spaces and punctuation follow what is around them
        j = stretch(i, lambda k: k not in _SETTLED)
        if j > i:
            between = i > 0 and j < size and kinds[i - 1] == kinds[j] == "L"
            kinds[i:j] = ["L" if between else "R"] * (j - i)
        i = max(j, i + 1)
    return kinds


def for_display(text: str) -> str:
    """The characters in the order they should be drawn, left to right."""
    text = str(text or "")
    if not is_rtl(text):
        return text
    runs = []
    for hebrew, group in groupby(zip(text, _directions(text)), key=lambda pair: pair[1] == "R"):
        run = "".join(ch for ch, _ in group)
        runs.append("".join(_MIRRORED.get(ch, ch) for ch in reversed(run)) if hebrew else run)
    return "".join(reversed(runs))


def _font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    for path in _FONTS[kind]:
        if os.path.exists(path):
            # BASIC: with the other engine the library reorders Hebrew by
            # itself, on machines that have it, and we would reverse it back.
            return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)
    raise RuntimeError("no font that can draw Hebrew is installed (fonts-dejavu-core)")


def _clean(text: str) -> str:
    text = re.sub(r"[*_`#]+", "", _UNDRAWABLE.sub("", str(text or "")))
    return re.sub(r"\s{2,}", " ", text).strip(" -—:")


def _wrap(text: str, font, limit: int) -> list[str]:
    """Lines measured in pixels. Counting letters cut the start off Hebrew lines."""
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and font.getlength(for_display(candidate)) > limit:
            lines.append(current)
            current = word
        else:
            current = candidate
    return lines + ([current] if current else [])


def draw(headline: str, brand: str, platform: str = "facebook") -> bytes:
    w, h = _SIZES.get(platform, (1200, 630))
    img = Image.new("RGB", (w, h))
    pen = ImageDraw.Draw(img)
    for y in range(h):
        part = y / h
        pen.line([(0, y), (w, y)], fill=(int(15 + part * 10), int(10 + part * 15), int(40 + part * 60)))

    grid = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    lines = ImageDraw.Draw(grid)
    for x in range(0, w, 80):
        lines.line([(x, 0), (x, h)], fill=(255, 255, 255, 18))
    for y in range(0, h, 80):
        lines.line([(0, y), (w, y)], fill=(255, 255, 255, 18))
    img = Image.alpha_composite(img.convert("RGBA"), grid).convert("RGB")
    pen = ImageDraw.Draw(img)

    for x in range(w):
        part = x / w
        pen.line(
            [(x, 0), (x, max(6, h // 100))],
            fill=(int(99 + part * 137), int(102 - part * 30), int(241 - part * 88)),
        )

    padding = w // 12
    text = _clean(headline)
    # As large as fits in three lines.
    for size in range(w // 16, w // 34, -2):
        font = _font("bold", size)
        rows = _wrap(text, font, w - 2 * padding)
        if len(rows) <= 3 and all(font.getlength(for_display(r)) <= w - 2 * padding for r in rows):
            break
    rows = rows[:4]

    step = int(size * 1.35)
    top = (h - len(rows) * step) // 2 - h // 30
    for i, row in enumerate(rows):
        shown = for_display(row)
        x = w - padding - pen.textlength(shown, font=font) if is_rtl(row) else padding
        y = top + i * step
        pen.text((x + 2, y + 2), shown, font=font, fill=(5, 5, 15))
        pen.text((x, y), shown, font=font, fill=(240, 240, 255))

    name = _clean(brand)[:40]
    if name:
        small = _font("regular", max(22, w // 44))
        shown = for_display(name)
        x = w - padding - pen.textlength(shown, font=small) if is_rtl(text or name) else padding
        pen.text((x, h - h // 9), shown, font=small, fill=(180, 155, 255))

    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def make(headline: str, brand: str, platform: str, base_url: str) -> str:
    """Draw the picture, store it, and return its address."""
    data = draw(headline, brand, platform)
    stem = f"post_{uuid.uuid4().hex}"
    hosted = media_store.upload(data, stem, resource_type="image")
    if hosted:
        return hosted
    if not base_url:
        raise RuntimeError("nowhere to serve the picture from")
    (UPLOAD_DIR / f"{stem}.png").write_bytes(data)
    return f"{base_url.rstrip('/')}/uploads/{stem}.png"
