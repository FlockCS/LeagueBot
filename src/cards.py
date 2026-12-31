# Draws each game's leaderboard card as an image. Discord's own cards can't put a picture
# on the left, share a width, or control their spacing, so we lay them out ourselves.
# Sized to stay readable when a phone shrinks the image to about 40%.

import io
import logging
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

logger = logging.getLogger(__name__)

_WIDTH = 900
_PAD = 26
_COVER = (150, 225)         # 2:3, like Steam's box art
_TITLE_LINE = 52
_PLAYER_LINE = 46
_BADGE = 48                 # diameter of the rank circle

_BACKGROUND = "#2b2d31"
_COVER_BACKGROUND = "#1e1f22"
_TEXT = "#f2f3f5"
_MUTED = "#b5bac1"
_BADGE_COLORS = ["#f1c40f", "#c0c7cf", "#cd7f32"]   # gold, silver, bronze, then grey
_BADGE_OTHER = "#4e5058"

_FONTS = Path(__file__).parent / "fonts"
_title_font = ImageFont.truetype(str(_FONTS / "Inter-SemiBold.otf"), 40)
_player_font = ImageFont.truetype(str(_FONTS / "Inter-Regular.otf"), 34)
_badge_font = ImageFont.truetype(str(_FONTS / "Inter-SemiBold.otf"), 28)


def hours_str(hours):
    # Every game is listed, so a few minutes of play is common; "0.0 hrs" reads as a bug.
    return "<0.1 hrs" if hours < 0.05 else f"{hours:.1f} hrs"


def _rounded_mask(size, radius):
    # Drawn at 4x and shrunk, because PIL doesn't smooth curves itself.
    mask = Image.new("L", (size[0] * 4, size[1] * 4))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * 4, fill=255)
    return mask.resize(size, Image.LANCZOS)


def _fetch_cover(url):
    # The art cropped to the cover size, or a blank cover: art never blocks the post.
    cover = Image.new("RGB", _COVER, _COVER_BACKGROUND)
    if not url:
        return cover
    try:
        res = requests.get(url, timeout=10)
        res.raise_for_status()
        art = Image.open(io.BytesIO(res.content)).convert("RGB")
    except Exception as e:
        logger.warning(f"No cover image from {url}: {e}")
        return cover
    if art.width < _COVER[0] // 2:   # a 32px icon: center it rather than blow it up
        art = art.resize((art.width * 2, art.height * 2), Image.LANCZOS)
        cover.paste(art, ((_COVER[0] - art.width) // 2, (_COVER[1] - art.height) // 2))
        return cover
    return ImageOps.fit(art, _COVER, Image.LANCZOS)


def _shorten(text, font, width):
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _wrap(text, font, width):
    # At most two lines, the second shortened if the name is longer still.
    words = text.split()
    first = ""
    while words and font.getlength(f"{first} {words[0]}".strip()) <= width:
        first = f"{first} {words.pop(0)}".strip()
    if not first:
        return [_shorten(text, font, width)]
    return [first] + ([_shorten(" ".join(words), font, width)] if words else [])


def render_card(rank, row):
    # rank: 0-based position. row: GamePlaytime. Returns PNG bytes.
    left = _PAD + _COVER[0] + _PAD
    right = _WIDTH - _PAD
    total = hours_str(row.total_hours)
    title_left = left + _BADGE + 16
    title = _wrap(row.game, _title_font, right - title_left - _title_font.getlength(total) - 24)

    text_height = _TITLE_LINE * len(title) + 10 + _PLAYER_LINE * len(row.players)
    height = max(_COVER[1], text_height) + 2 * _PAD

    card = Image.new("RGB", (_WIDTH, height), _BACKGROUND)
    card.paste(_fetch_cover(row.image_url), (_PAD, _PAD), _rounded_mask(_COVER, 12))

    draw = ImageDraw.Draw(card)
    y = _PAD
    middle = y + _TITLE_LINE // 2
    medal = rank < len(_BADGE_COLORS)
    badge = Image.new("RGB", (_BADGE, _BADGE), _BADGE_COLORS[rank] if medal else _BADGE_OTHER)
    card.paste(badge, (left, middle - _BADGE // 2), _rounded_mask((_BADGE, _BADGE), _BADGE // 2))
    draw.text((left + _BADGE // 2, middle), str(rank + 1), _BACKGROUND if medal else _TEXT, _badge_font, "mm")
    draw.text((right, middle), total, _TEXT, _title_font, "rm")
    for line in title:
        draw.text((title_left, y + _TITLE_LINE // 2), line, _TEXT, _title_font, "lm")
        y += _TITLE_LINE

    y += 10
    for name, hours in row.players:
        middle = y + _PLAYER_LINE // 2
        draw.text((left, middle), _shorten(name, _player_font, right - left - 200), _MUTED, _player_font, "lm")
        draw.text((right, middle), hours_str(hours), _MUTED, _player_font, "rm")
        y += _PLAYER_LINE

    card.putalpha(_rounded_mask(card.size, 20))
    out = io.BytesIO()
    card.save(out, "PNG", optimize=True)
    return out.getvalue()
