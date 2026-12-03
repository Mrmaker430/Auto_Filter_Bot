"""Create cinematic artwork from TMDB images (no AI image generation)."""
import asyncio
import logging
import os
from io import BytesIO

import aiohttp
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

logger = logging.getLogger(__name__)

WIDE_SIZE = (1280, 720)
PORTRAIT_SIZE = (720, 1080)
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _font(size, bold=True):
    path = FONT_BOLD if bold else FONT_REGULAR
    try:
        return ImageFont.truetype(path, size=size)
    except OSError:
        return ImageFont.load_default()


async def _download(url, session):
    if not url:
        return None
    try:
        async with session.get(url) as response:
            if response.status != 200:
                return None
            raw = await response.read()
        image = Image.open(BytesIO(raw)).convert("RGB")
        image.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
        return image
    except Exception as exc:
        logger.warning("TMDB artwork download failed: %s", exc)
        return None


def _cover(image, size):
    return ImageOps.fit(image, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))


def _wrap_title(draw, title, font, max_width, max_lines=3):
    words = str(title or "Untitled").split()
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .") + "…"
    return lines


def _draw_title(draw, title, x, y, max_width, max_size):
    size = max_size
    while size > 30:
        font = _font(size)
        lines = _wrap_title(draw, title, font, max_width)
        if all(draw.textbbox((0, 0), line, font=font)[2] <= max_width for line in lines):
            break
        size -= 4
    font = _font(size)
    for line in lines:
        # Layered shadow and thick outline give the title a designed logo treatment.
        draw.text((x + 4, y + 7), line, font=font, fill=(0, 0, 0, 220), stroke_width=5, stroke_fill=(0, 0, 0, 220))
        draw.text((x, y), line, font=font, fill=(255, 239, 105, 255), stroke_width=2, stroke_fill=(34, 24, 18, 255))
        y += int(size * 1.08)
    return y


def _make_artwork(poster, backdrop, details, landscape):
    size = WIDE_SIZE if landscape else PORTRAIT_SIZE
    source = (backdrop if landscape else poster) or (poster if landscape else backdrop)
    if source is None:
        return None

    canvas = _cover(source, size).convert("RGBA")
    # Cinematic contrast and a dark gradient preserve legibility without hiding the TMDB art.
    base = ImageEnhance.Color(canvas.convert("RGB")).enhance(1.12)
    base = ImageEnhance.Contrast(base).enhance(1.08).convert("RGBA")
    canvas = base
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    if landscape:
        for x in range(size[0]):
            alpha = int(205 * (1 - x / size[0]) ** 1.55)
            od.line((x, 0, x, size[1]), fill=(5, 8, 15, alpha))
        title_x, title_y, title_width, title_size = 70, 340, 700, 78
        badge_y = 610
    else:
        for y in range(size[1]):
            alpha = int(210 * (y / size[1]) ** 2.0)
            od.line((0, y, size[0], y), fill=(4, 7, 14, alpha))
        title_x, title_y, title_width, title_size = 42, 690, size[0] - 84, 65
        badge_y = 970
    canvas = Image.alpha_composite(canvas, overlay)
    draw = ImageDraw.Draw(canvas)

    title = details.get("title") or details.get("name") or "Untitled"
    year = details.get("year") or ""
    rating = details.get("rating")
    genres = details.get("genres") or []
    if isinstance(genres, str):
        genres = [g.strip() for g in genres.split(",") if g.strip()]

    end_y = _draw_title(draw, title, title_x, title_y, title_width, title_size)
    meta_font = _font(27 if landscape else 24)
    meta = "  •  ".join(x for x in [str(year) if year else "", f"★ {rating}/10" if rating not in (None, "", "N/A", "0") else "", " / ".join(genres[:2])] if x)
    if meta:
        draw.text((title_x, min(end_y + 10, badge_y - 42)), meta, font=meta_font, fill=(255, 255, 255, 245), stroke_width=2, stroke_fill=(0, 0, 0, 180))

    # Small TMDB attribution is included on the generated composition.
    credit_font = _font(16, bold=False)
    draw.text((size[0] - 170, size[1] - 30), "ARTWORK • TMDB", font=credit_font, fill=(255, 255, 255, 190), stroke_width=1, stroke_fill=(0, 0, 0, 150))

    out = BytesIO()
    canvas.convert("RGB").save(out, format="JPEG", quality=90, optimize=True)
    out.seek(0)
    out.name = "tmdb-cinematic-artwork.jpg"
    return out


async def create_tmdb_artwork(details, landscape=False):
    """Return a BytesIO Telegram can send as photo, or None if TMDB art is unavailable."""
    if not details:
        return None
    poster_url = details.get("poster_url") or details.get("poster")
    backdrop_url = details.get("backdrop_url") or details.get("backdrop")
    timeout = aiohttp.ClientTimeout(total=18)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            poster, backdrop = await asyncio.gather(
                _download(poster_url, session),
                _download(backdrop_url, session),
            )
        return await asyncio.to_thread(_make_artwork, poster, backdrop, details, landscape)
    except Exception:
        logger.exception("Could not create TMDB cinematic artwork")
        return None
