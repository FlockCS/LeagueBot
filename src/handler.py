# Lambda entry point. AWS EventBridge fires this once per day at 9 AM ET (see CDK
# stack). `context` is passed by AWS and unused, but the signature is required.
#
# Test mode: invoke with {"test": true} to post a board built from real, current data
# and labelled TESTING, without saving or deleting anything in DynamoDB. Add
# "weekly": true to include the weekly recap on any day. Without "test", a manual
# invoke is a REAL run: it posts as normal and overwrites today's snapshots.

import logging

# Lambda captures the root logger but defaults to WARNING. Set INFO so all
# logger.info() calls from the sources, aggregator, and discord appear in CloudWatch.
logging.getLogger().setLevel(logging.INFO)

from datetime import datetime
from zoneinfo import ZoneInfo
from src.unified_leaderboard import build, group_by_game
from src.discord import send_leaderboard, send_notice

RESET_NOTICE = (
    "\U0001f527 Fixing things up \u2014 we're rebuilding playtime baselines after a system update. "
    "Rankings resume tomorrow."  # 🔧
)


def handler(event, context):
    test = bool(event.get("test"))
    include_weekly = test and bool(event.get("weekly"))

    # `now` is the moment of this run in Eastern time — the "posting time." The daily
    # window is the trailing 24h ending here (i.e. previous post → this post), so
    # every source reports the same span. Passed through so the message labels it too.
    now = datetime.now(ZoneInfo("America/New_York"))

    # One collection pass across all sources yields both merged leaderboards plus the
    # true start of each window (measured from the reference snapshot, not assumed).
    daily, weekly, daily_start, weekly_start, resetting = build(now, dry_run=test)

    # On a snapshot reset/migration there's no baseline to diff Steam against, so any
    # board would misstate playtime. Say so once instead of posting a misleading ranking.
    if resetting:
        if test:
            # Also the case on Sundays after the real run, which clears older snapshots.
            return {"statusCode": 200, "body": "No earlier Steam snapshot to compare against; nothing posted"}
        send_notice(RESET_NOTICE)
        return {"statusCode": 200, "body": "Baseline reset; notice posted"}

    # Daily leaderboard posts every day (skip if nobody played).
    if daily:
        send_leaderboard(group_by_game(daily), "daily", daily_start, now, test=test)

    # Weekly recap is added on Sundays (weekday() == 6).
    if (now.weekday() == 6 or include_weekly) and weekly:
        send_leaderboard(group_by_game(weekly), "weekly", weekly_start, now, test=test)

    return {"statusCode": 200, "body": "Done"}
