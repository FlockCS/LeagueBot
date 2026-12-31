import base64
import json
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

# Discord sizes each card to its content, but a card holding an image is as wide as that
# image. This transparent 400x2 PNG in every card makes them all the same width.
_SPACER_NAME = "spacer.png"
_SPACER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAZAAAAACCAYAAAB2ZoowAAAAGklEQVR42u3BMQEAAADCoPVPbQsvoAAAAF4G"
    "DIIAAe/jJcgAAAAASUVORK5CYII="
)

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


def _game_embed(rank, row):
    # One card per game, with its art as a thumbnail on the right (Discord offers no left).
    place = _MEDALS[rank] if rank < len(_MEDALS) else f"{rank + 1}."
    hours = f" — {_hours_str(row.total_hours)}"
    lines = [f"• {name} — {_hours_str(h)}" for name, h in row.players]
    embed = {
        "title": f"{place} {row.game}"[:_MAX_TITLE_CHARS - len(hours)] + hours,
        "description": "\n".join(lines),
        "image": {"url": f"attachment://{_SPACER_NAME}"},
    }
    if row.image_url:
        embed["thumbnail"] = {"url": row.image_url}
    return embed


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
    groups = _split_embeds([_game_embed(i, row) for i, row in enumerate(rows)])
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
    if embeds:
        # A message with a file goes as multipart, with the usual JSON in payload_json.
        res = requests.post(
            _webhook_url,
            data={"payload_json": json.dumps({"content": content, "embeds": embeds})},
            files={"files[0]": (_SPACER_NAME, _SPACER_PNG, "image/png")},
        )
    else:
        res = requests.post(_webhook_url, json={"content": content})
    res.raise_for_status()
