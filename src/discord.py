import json
import logging
import boto3
import requests
from src.cards import hours_str, render_card

logger = logging.getLogger(__name__)

_ssm = boto3.client("ssm", region_name="us-east-1")
_webhook_url = _ssm.get_parameter(Name="/leaguebot/discord-webhook-url", WithDecryption=True)["Parameter"]["Value"]

# Discord accepts at most 10 files per message, and each game's card is one image.
_MAX_CARDS = 10

# "Components V2" messages stack text and images in order, each at full width. Without
# them, Discord tiles several images into a cropped grid. (type 10: text, 12: gallery)
_COMPONENTS_V2 = 1 << 15

# Put above every message of a test post so nobody mistakes it for the real board.
_TEST_LABEL = "\U0001f9ea **TESTING** (not the official leaderboard)\n"  # 🧪


def _window_str(start, now):
    # Both bounds are actual datetimes — `start` is the true window start (the previous
    # post/snapshot time, measured, not assumed) and `now` is this posting time. Full
    # timestamps are shown so the window is unambiguous.
    fmt = "%b %d %I:%M %p %Z"
    return f"{start.strftime(fmt)} → {now.strftime(fmt)}"


def _alt_text(rank, row):
    # What the card says, for screen readers and for when images don't load.
    players = ", ".join(f"{name} {hours_str(h)}" for name, h in row.players)
    return f"{rank + 1}. {row.game}, {hours_str(row.total_hours)}: {players}"[:1024]


def send_leaderboard(rows, period, start, now, test=False):
    # rows: list[GamePlaytime] already sorted by total hours descending.
    # period: "daily" or "weekly" (selects the header). `start`/`now` are the real
    # window bounds used for the label. Draws a card for every game with a per-player breakdown
    # and posts to Discord. Callers guard against empty rows, but we no-op defensively.
    if not rows:
        logger.info(f"No {period} rows — skipping post")
        return

    if period == "weekly":
        header = "\U0001f4c5 Weekly Recap"   # 📅
    else:
        header = "\U0001f3ae What We Played Today"  # 🎮

    title = f"**{header}:**\n_{_window_str(start, now)}_"
    cards = [(render_card(i, row), _alt_text(i, row)) for i, row in enumerate(rows)]
    for i in range(0, len(cards), _MAX_CARDS):
        # Only the first message carries the title; every one carries the test label.
        content = (_TEST_LABEL if test else "") + (title if i == 0 else "")
        _post(content, cards[i:i + _MAX_CARDS])
    logger.info(f"{period.capitalize()} leaderboard posted to Discord ({len(cards)} games)")


def send_notice(message):
    # Plain announcement with no leaderboard (e.g. a snapshot reset day).
    _post(message)
    logger.info("Notice posted to Discord")


def _post(content, cards=()):
    # cards: [(png_bytes, alt_text)], shown one under another below the text.
    if not cards:
        res = requests.post(_webhook_url, json={"content": content})
        res.raise_for_status()
        return

    components = [{"type": 10, "content": content}] if content else []
    files = {}
    for i, (png, alt) in enumerate(cards):
        files[f"files[{i}]"] = (f"game{i}.png", png, "image/png")
        components.append({
            "type": 12,
            "items": [{"media": {"url": f"attachment://game{i}.png"}, "description": alt}],
        })
    res = requests.post(
        _webhook_url,
        params={"with_components": "true"},
        data={"payload_json": json.dumps({"flags": _COMPONENTS_V2, "components": components})},
        files=files,
    )
    res.raise_for_status()
