import logging
import boto3
import requests

logger = logging.getLogger(__name__)

_ssm = boto3.client("ssm", region_name="us-east-1")
_webhook_url = _ssm.get_parameter(Name="/leaguebot/discord-webhook-url", WithDecryption=True)["Parameter"]["Value"]

_MEDALS = ["\U0001f947", "\U0001f948", "\U0001f949"]  # 🥇 🥈 🥉

# Discord's per-message limits: 10 embeds and 6,000 characters across them (we stay a
# little under), and 256 characters per card title.
_MAX_EMBEDS = 10
_MAX_EMBED_CHARS = 5500
_MAX_TITLE_CHARS = 256

# Discord makes each card as wide as its longest line and has no width setting, so we pad
# every card's "total" line with blanks to the width of the longest line on the board.
# Discord's font isn't available to measure, so these are Arial's letter widths (in ems,
# close enough to land within a few pixels). Names wrap at _MAX_LINE_PX, which is about
# what fits beside a cover on a phone; anything wider would wrap there, blanks included.
_CHAR_EMS = {
    char: ems for chars, ems in (
        ("ijl'|", 0.22), (" !,./:;ftI[]", 0.28), ("r()-", 0.33), ("cksvxyzJ", 0.5),
        ("FTZ+<>=~", 0.6), ("ABEKPSVXY&", 0.67), ("CDHNRUw", 0.72), ("GOQ", 0.78),
        ("mM", 0.83), ("W%@", 0.92), ("\u2014\u2026\u2122", 1.0), ("".join(_MEDALS), 1.35),
    ) for char in chars
}
_TITLE_PX, _TEXT_PX = 16 * 1.05, 14   # font sizes; titles are bold, so slightly wider
_MAX_LINE_PX = 210
_EN_SPACE, _SIXTH_SPACE = "\u2002", "\u2006"   # 1/2 and 1/6 em wide
_BLANK = "\u2800"   # an empty letter: blanks at the very end of a line would be ignored

# Put above every message of a test post so nobody mistakes it for the real board.
_TEST_LABEL = "\U0001f9ea **TESTING** (not the official leaderboard)\n"  # 🧪


def _window_str(start, now):
    # Both bounds are actual datetimes — `start` is the true window start (the previous
    # post/snapshot time, measured, not assumed) and `now` is this posting time. Full
    # timestamps are shown so the window is unambiguous.
    fmt = "%b %d %I:%M %p %Z"
    return f"{start.strftime(fmt)} → {now.strftime(fmt)}"


def _hours_str(hours):
    # Every game is listed, so a few minutes of play is common; "0.0 hrs" reads as a bug.
    return "<0.1 hrs" if hours < 0.05 else f"{hours:.1f} hrs"


def _px(text, font_px):
    return sum(_CHAR_EMS.get(char, 0.56) for char in text) * font_px


def _wrap(text, font_px):
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and _px(longer, font_px) > _MAX_LINE_PX:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def _pad(text, target_px):
    sixths = max(0, round((target_px - _px(text, _TEXT_PX)) / (_TEXT_PX / 6)))
    return text + _EN_SPACE * (sixths // 3) + _SIXTH_SPACE * (sixths % 3) + _BLANK


def _game_embeds(rows):
    # One card per game, with its cover on the right, all padded to the same width.
    cards = []
    for rank, row in enumerate(rows):
        place = _MEDALS[rank] if rank < len(_MEDALS) else f"{rank + 1}."
        title = _wrap(f"{place} {row.game}"[:_MAX_TITLE_CHARS - 20], _TITLE_PX)
        total = f"{_hours_str(row.total_hours)} total"
        players = [f"• {name} — {_hours_str(hours)}" for name, hours in row.players]
        cards.append((title, total, players, row.image_url))

    widest = max(
        width for title, total, players, _url in cards
        for width in [_px(line, _TITLE_PX) for line in title] + [_px(line, _TEXT_PX) for line in [total, *players]]
    )
    embeds = []
    for title, total, players, image_url in cards:
        embed = {"title": "\n".join(title), "description": "\n".join([_pad(total, widest), *players])}
        if image_url:
            embed["thumbnail"] = {"url": image_url}
        embeds.append(embed)
    return embeds


def _split_embeds(embeds):
    # Pack the cards, in order, into as few messages as Discord's limits allow.
    groups = [[]]
    chars = 0
    for embed in embeds:
        size = len(embed["title"]) + len(embed["description"])
        if groups[-1] and (len(groups[-1]) == _MAX_EMBEDS or chars + size > _MAX_EMBED_CHARS):
            groups.append([])
            chars = 0
        groups[-1].append(embed)
        chars += size
    return groups


def send_leaderboard(rows, period, start, now, test=False):
    # rows: list[GamePlaytime] already sorted by total hours descending.
    # period: "daily" or "weekly" (selects the header). `start`/`now` are the real
    # window bounds used for the label. Renders every game with a per-player breakdown
    # and posts to Discord. Callers guard against empty rows, but we no-op defensively.
    if not rows:
        logger.info(f"No {period} rows — skipping post")
        return

    if period == "weekly":
        header = "\U0001f4c5 Weekly Recap"   # 📅
    else:
        header = "\U0001f3ae What We Played Today"  # 🎮

    title = f"**{header}:**\n_{_window_str(start, now)}_"
    groups = _split_embeds(_game_embeds(rows))
    for i, embeds in enumerate(groups):
        # Only the first message carries the title; every one carries the test label.
        content = (_TEST_LABEL if test else "") + (title if i == 0 else "")
        _post(content, embeds)
    logger.info(f"{period.capitalize()} leaderboard posted to Discord ({len(groups)} message(s))")


def send_notice(message):
    # Plain announcement with no leaderboard (e.g. a snapshot reset day).
    _post(message)
    logger.info("Notice posted to Discord")


def _post(content, embeds=None):
    payload = {"content": content}
    if embeds:
        payload["embeds"] = embeds
    res = requests.post(_webhook_url, json=payload)
    res.raise_for_status()
