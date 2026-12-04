"""Compose TMDB-only cinematic artwork using the original backdrop, poster and title logo."""
import asyncio
import logging
from io import BytesIO

import aiohttp
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps
from info import UPDATE_CHNL_LNK

logger = logging.getLogger(__name__)

CANVAS_SIZE = (1920, 1080)
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _font(size, bold=True):
    try:
        return ImageFont.truetype(FONT_BOLD if bold else FONT_REGULAR, size=size)
    except OSError:
        return ImageFont.load_default()


async def _download_image(url, session):
    if not url:
        return None
    try:
        async with session.get(url) as response:
            if response.status != 200:
                logger.warning("TMDB image returned HTTP %s: %s", response.status, url)
                return None
            raw = await response.read()
        image = Image.open(BytesIO(raw))
        image.load()
        return image.convert("RGBA")
    except Exception as exc:
        logger.warning("Unable to download TMDB artwork: %s", exc)
        return None


def _cover(image, size):
    return ImageOps.fit(
        image.convert("RGB"),
        size,
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.45)
    ).convert("RGBA")


def _paste_poster(canvas, poster, box):
    x, y, width, height = box
    if poster is None:
        return
    fitted = ImageOps.contain(
        poster.convert("RGBA"),
        (width, height),
        method=Image.Resampling.LANCZOS
    )
    px = x + (width - fitted.width) // 2
    py = y + (height - fitted.height) // 2

    shadow = Image.new("RGBA", (fitted.width + 24, fitted.height + 24), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (8, 8, fitted.width + 16, fitted.height + 16),
        radius=24,
        fill=(0, 0, 0, 190)
    )
    canvas.alpha_composite(shadow, (px - 12, py - 8))

    mask = Image.new("L", fitted.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, fitted.width - 1, fitted.height - 1),
        radius=20,
        fill=255
    )
    canvas.paste(fitted, (px, py), mask)
    ImageDraw.Draw(canvas).rounded_rectangle(
        (px - 2, py - 2, px + fitted.width + 1, py + fitted.height + 1),
        radius=22,
        outline=(255, 255, 255, 225),
        width=4
    )


def _paste_logo(canvas, logo, box):
    x, y, max_width, max_height = box
    if logo is None:
        return None
    logo = logo.convert("RGBA")
    if logo.width < 2 or logo.height < 2:
        return None
    scale = min(max_width / logo.width, max_height / logo.height)
    width = max(1, int(logo.width * scale))
    height = max(1, int(logo.height * scale))
    logo = logo.resize((width, height), Image.Resampling.LANCZOS)
    canvas.alpha_composite(logo, (x, y))
    return y + height


def _draw_badge(draw, x, y, label, fill, font, text_fill=(255, 255, 255, 255)):
    padding_x, padding_y = 20, 10
    bbox = draw.textbbox((0, 0), label, font=font)
    width = bbox[2] - bbox[0] + padding_x * 2
    height = 48
    draw.rounded_rectangle(
        (x, y, x + width, y + height),
        radius=12,
        fill=fill
    )
    draw.text(
        (x + padding_x, y + padding_y - bbox[1]),
        label,
        font=font,
        fill=text_fill
    )
    return x + width + 16


def _wrap_text(text, font, max_width, max_lines=3):
    words = str(text or "").split()
    lines, current = [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if font.getlength(candidate) <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
            if len(lines) >= max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) == max_lines and len(" ".join(lines).split()) < len(words):
        lines[-1] = lines[-1].rstrip(" .") + "…"
    return lines


def _render(poster, backdrop, logo, details, channel_handle):
    if backdrop is None:
        return None

    width, height = CANVAS_SIZE
    canvas = _cover(backdrop, CANVAS_SIZE)
    rgb = ImageEnhance.Color(canvas.convert("RGB")).enhance(1.08)
    rgb = ImageEnhance.Contrast(rgb).enhance(1.08)
    canvas = rgb.convert("RGBA")

    # Cinematic gradients retain the original TMDB backdrop while keeping text legible.
    overlay = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    for x in range(width):
        alpha = min(238, int(218 * (1 - x / width) ** 0.78 + 28))
        overlay_draw.line((x, 0, x, height), fill=(5, 8, 14, alpha))
    for y in range(height // 2, height):
        alpha = int(175 * ((y - height // 2) / (height // 2)) ** 1.45)
        overlay_draw.line((0, y, width, y), fill=(0, 0, 0, alpha))
    canvas = Image.alpha_composite(canvas, overlay)

    poster_x, poster_y = 76, 515
    poster_w, poster_h = 330, 490
    _paste_poster(canvas, poster, (poster_x, poster_y, poster_w, poster_h))

    content_x = poster_x + poster_w + 58
    content_width = width - content_x - 80
    logo_y = poster_y + 5
    logo_end = _paste_logo(canvas, logo, (content_x, logo_y, content_width, 158))

    draw = ImageDraw.Draw(canvas)
    # No generic title is drawn: if TMDB has no official logo, we do not fake one.
    badge_y = min((logo_end + 30) if logo_end else (logo_y + 185), 735)
    badge_font = _font(25)
    current_x = content_x

    rating = details.get("rating")
    if rating not in (None, "", "N/A", "0", "0.0"):
        try:
            rating = f"{float(rating):.1f}"
        except (TypeError, ValueError):
            rating = str(rating)
        current_x = _draw_badge(
            draw, current_x, badge_y, f"★ {rating}",
            (35, 35, 35, 235), badge_font
        )

    current_x = _draw_badge(
        draw, current_x, badge_y, "TMDB",
        (230, 190, 35, 255), badge_font, (15, 15, 15, 255)
    )

    year = details.get("year")
    if year:
        current_x = _draw_badge(
            draw, current_x, badge_y, str(year),
            (190, 25, 35, 245), badge_font
        )

    genres = details.get("genres") or []
    if isinstance(genres, str):
        genres = [item.strip() for item in genres.replace("#", "").split(",") if item.strip()]
    if genres:
        current_x = _draw_badge(
            draw, current_x, badge_y, str(genres[0]).upper(),
            (220, 82, 18, 245), badge_font
        )

    if channel_handle:
        handle = str(channel_handle)
        if not handle.startswith("@"):
            handle = "@" + handle
        _draw_badge(
            draw, current_x, badge_y, "✈ " + handle,
            (0, 118, 185, 245), badge_font
        )

    plot = details.get("plot") or ""
    if isinstance(plot, list):
        plot = plot[0] if plot else ""
    if plot and plot != "N/A":
        plot_font = _font(29)
        plot_y = badge_y + 82
        for line in _wrap_text(plot, plot_font, content_width, max_lines=3):
            draw.text(
                (content_x, plot_y),
                line,
                font=plot_font,
                fill=(245, 245, 245, 245),
                stroke_width=1,
                stroke_fill=(0, 0, 0, 160)
            )
            plot_y += 43

    output = BytesIO()
    canvas.convert("RGB").save(output, format="JPEG", quality=94, optimize=True)
    output.seek(0)
    output.name = "tmdb-cinematic-artwork.jpg"
    return output


async def create_tmdb_artwork(details, landscape=True, channel_handle=None):
    """Return a Telegram-ready image composed only from TMDB artwork."""
    if not details:
        return None

    poster_url = details.get("poster_url") or details.get("poster")
    backdrop_url = details.get("backdrop_url") or details.get("backdrop")
    logo_url = details.get("logo_url") or details.get("logo")

    if not channel_handle and UPDATE_CHNL_LNK and "t.me/" in UPDATE_CHNL_LNK:
        channel_handle = "@" + UPDATE_CHNL_LNK.split("t.me/")[-1].strip("/@")

    timeout = aiohttp.ClientTimeout(total=20, connect=8)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            poster, backdrop, logo = await asyncio.gather(
                _download_image(poster_url, session),
                _download_image(backdrop_url, session),
                _download_image(logo_url, session),
            )
        if backdrop is None:
            return None
        # Keep the same reference composition for search previews and update posts.
        return await asyncio.to_thread(
            _render, poster, backdrop, logo, details, channel_handle
        )
    except Exception:
        logger.exception("Could not create TMDB cinematic artwork")
        return None
