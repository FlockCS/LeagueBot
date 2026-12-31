# League (Riot) playtime source. Unlike Steam, Riot's match API returns exact game
# durations for an arbitrary time window, so:
#   daily  = live query over [window_start, now], summed to hours
#   weekly = SUM of the last 7 persisted daily records (src/riot_snapshot.py)
# window_start is supplied by the aggregator (the previous post/snapshot time), so the
# daily window matches Steam's snapshot-to-snapshot span exactly — both sources cover
# the same period. We persist each day's computed hours and sum them for the weekly
# recap rather than re-querying a week of matches, which would blow the 5-min Lambda
# timeout under the Riot dev-key rate limit (100 req / 2 min).

import logging
import time
from datetime import timedelta
from src.config import LEAGUE_ICON_URL, PLAYERS
from src.models import PlayerPlaytime
from src.riot_api import get_puuid, calculate_hours
from src.riot_snapshot import save_daily, load_week, delete_daily_before

logger = logging.getLogger(__name__)

GAME_NAME = "League of Legends"


def _riot_players():
    # Roster rows tracked on League (those carrying a riot handle).
    return [p for p in PLAYERS if p.get("riot")]


def _week_start(today):
    return today - timedelta(days=today.weekday())


def _daily(now, window_start, dry_run):
    # Live-query League hours per player over [window_start, now] and persist each
    # result (keyed by the posting day) so the weekly recap can sum it later.
    # window_start is the real start of the window (the previous post/snapshot time),
    # so League covers exactly the same span the Steam side does. Riot's match query
    # takes startTime/endTime as epoch seconds.
    today = now.date()
    start_ts = int(window_start.timestamp())
    end_ts = int(now.timestamp())
    logger.info(f"Collecting League playtime for {window_start} -> {now}")
    results = []

    for player in _riot_players():
        player_id = player["player_id"]
        name = player["name"]
        game_name = player["riot"]["game_name"]
        tag_line = player["riot"]["tag_line"]

        puuid = get_puuid(game_name, tag_line)
        if not puuid:
            logger.warning(f"Skipping {name} ({game_name}#{tag_line}): no PUUID")
            continue
        time.sleep(1.2)

        hours = calculate_hours(puuid, start_ts, end_ts)
        if hours > 0:
            if not dry_run:
                save_daily(today, player_id, name, hours)
            results.append(PlayerPlaytime(
                person_id=player_id,
                display_name=name,
                games={GAME_NAME: hours},
                icons={GAME_NAME: LEAGUE_ICON_URL},
            ))
            logger.info(f"{name}: {hours:.1f} League hrs yesterday")

    return results


def _weekly(now, daily, dry_run):
    # Sum each player's persisted daily records from this Monday forward. Missing
    # days simply contribute nothing (graceful bootstrap over the first week).
    # Starting at Monday is correct here (unlike Steam's snapshot anchor): each record
    # is keyed by its posting day and covers the span *ending* then, so Monday's
    # record holds Sunday -> Monday and the Mon..Sun records span Sunday to Sunday.
    today = now.date()
    week_start = _week_start(today)
    weekly = []

    # A dry run doesn't save today's hours, so count the freshly computed ones in place
    # of whatever today's record holds (nothing, or the last real run's older figure).
    unsaved = {row.person_id: row.total_hours for row in daily} if dry_run else {}

    for player in _riot_players():
        player_id = player["player_id"]
        records = load_week(week_start, player_id)
        if player_id in unsaved:
            records = [r for r in records if r["date"] != today.isoformat()]
        total = sum(float(r["hours"]) for r in records) + unsaved.get(player_id, 0)
        if total > 0:
            weekly.append(PlayerPlaytime(
                person_id=player_id,
                display_name=player["name"],
                games={GAME_NAME: total},
                icons={GAME_NAME: LEAGUE_ICON_URL},
            ))
            logger.info(f"{player['name']}: {total:.1f} League hrs this week")

    # Monday cleanup: drop last week's records after the recap window rolls over,
    # mirroring the Steam snapshot cleanup.
    if today.weekday() == 0 and not dry_run:
        logger.info("Monday cleanup: deleting League records before today")
        for player in _riot_players():
            delete_daily_before(today, player["player_id"])

    return weekly


def collect(now, window_start, dry_run=False):
    # `now` is the posting-time datetime; `window_start` is the start of the daily
    # window (the previous post/snapshot time, chosen by the aggregator so both
    # sources cover the same span). Returns (daily, weekly). _daily persists today's
    # records first so _weekly's sum includes them. dry_run never saves or deletes one.
    daily = _daily(now, window_start, dry_run)
    weekly = _weekly(now, daily, dry_run)
    return daily, weekly
