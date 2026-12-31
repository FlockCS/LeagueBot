import logging
import textwrap
from urllib.parse import quote
import boto3
import requests

logger = logging.getLogger(__name__)

_ssm = boto3.client("ssm", region_name="us-east-1")
_webhook_url = _ssm.get_parameter(Name="/leaguebot/discord-webhook-url", WithDecryption=True)["Parameter"]["Value"]

_MEDALS = ["\U0001f947", "\U0001f948", "\U0001f949"]  # 🥇 🥈 🥉

# Discord's "Components V2" messages: 40 components and 4,000 characters of text each (we
# stay a little under). A game's card is 3 components: the box, its banner, its text.
_COMPONENTS_V2 = 1 << 15
_TEXT, _GALLERY, _CONTAINER = 10, 12, 17
_MAX_CARDS = 12
_MAX_CHARS = 3800

# Discord makes a card as wide as its widest content, up to 600px, and has no width
# setting. So banners are shrunk to 280px (by wsrv.nl, a free image resizer), and game
# names wrap before they get wider than that: about half width, and the same for all.
# Phones stretch a banner to the full card, so only its shape makes it smaller there:
# hence a short strip.
_BANNER_URL = "https://wsrv.nl/?url={}&w=280&h=45&fit=cover&a=attention&q=90"
_NAME_CHARS = 26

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


def _game_card(rank, row):
    # A box with the game's banner on top, then its name, total and players.
    place = _MEDALS[rank] if rank < len(_MEDALS) else f"{rank + 1}."
    name_lines = textwrap.wrap(f"{place} {row.game}", _NAME_CHARS)
    text = "\n".join(f"**{line}**" for line in name_lines) + f"\n{_hours_str(row.total_hours)} total"
    for name, hours in row.players:
        text += f"\n• {name} — {_hours_str(hours)}"
    parts = [{"type": _TEXT, "content": text}]
    if row.image_url:
        banner = {"media": {"url": _BANNER_URL.format(quote(row.image_url, safe=""))}, "description": row.game[:1024]}
        parts.insert(0, {"type": _GALLERY, "items": [banner]})
    return {"type": _CONTAINER, "components": parts}


def _split_cards(cards):
    # Pack the cards, in order, into as few messages as Discord's limits allow.
    groups = [[]]
    chars = 0
    for card in cards:
        size = len(card["components"][-1]["content"])
        if groups[-1] and (len(groups[-1]) == _MAX_CARDS or chars + size > _MAX_CHARS):
            groups.append([])
            chars = 0
        groups[-1].append(card)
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
    groups = _split_cards([_game_card(i, row) for i, row in enumerate(rows)])
    for i, cards in enumerate(groups):
        # Only the first message carries the title; every one carries the test label.
        content = (_TEST_LABEL if test else "") + (title if i == 0 else "")
        _post(content, cards)
    logger.info(f"{period.capitalize()} leaderboard posted to Discord ({len(groups)} message(s))")


def send_notice(message):
    # Plain announcement with no leaderboard (e.g. a snapshot reset day).
    _post(message)
    logger.info("Notice posted to Discord")


def _post(content, cards=None):
    if cards:
        text = [{"type": _TEXT, "content": content}] if content else []
        payload = {"flags": _COMPONENTS_V2, "components": text + cards}
        # Discord ignores components from a plain webhook unless asked to respect them.
        res = requests.post(_webhook_url, params={"with_components": "true"}, json=payload)
    else:
        res = requests.post(_webhook_url, json={"content": content})
    res.raise_for_status()
