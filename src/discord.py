import logging
import boto3
import requests

logger = logging.getLogger(__name__)

_ssm = boto3.client("ssm", region_name="us-east-1")
_webhook_url = _ssm.get_parameter(Name="/leaguebot/discord-webhook-url", WithDecryption=True)["Parameter"]["Value"]

_MEDALS = ["\U0001f947", "\U0001f948", "\U0001f949"]  # 🥇 🥈 🥉

# Discord rejects webhook messages over 2,000 characters; stay a little under it.
_MAX_MESSAGE_CHARS = 1900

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


def _game_block(rank, row):
    medal = f"{_MEDALS[rank]} " if rank < len(_MEDALS) else ""
    lines = [f"{medal}**{row.game}** — {_hours_str(row.total_hours)}"]
    lines += [f"   • {name} — {_hours_str(hours)}" for name, hours in row.players]
    return "\n".join(lines)


def _split_messages(blocks):
    # Pack blocks into as few messages as fit under Discord's limit, never splitting a
    # game from its players. (A single block is at most one line per roster member.)
    messages = [blocks[0]]
    for block in blocks[1:]:
        combined = f"{messages[-1]}\n\n{block}"
        if len(combined) <= _MAX_MESSAGE_CHARS:
            messages[-1] = combined
        else:
            messages.append(block)
    return messages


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
    messages = _split_messages([title] + [_game_block(i, row) for i, row in enumerate(rows)])
    for message in messages:
        _post(_TEST_LABEL + message if test else message)
    logger.info(f"{period.capitalize()} leaderboard posted to Discord ({len(messages)} message(s))")


def send_notice(message):
    # Plain announcement with no leaderboard (e.g. a snapshot reset day).
    _post(message)
    logger.info("Notice posted to Discord")


def _post(content):
    res = requests.post(_webhook_url, json={"content": content})
    res.raise_for_status()
