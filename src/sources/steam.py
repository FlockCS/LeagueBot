# Steam playtime source. Steam's API only exposes LIFETIME per-game totals, so we
# store one snapshot per player per day (src/steam_snapshot.py) and diff:
#   daily  = today's totals - yesterday's snapshot
#   weekly = today's totals - the previous Sunday's snapshot
# Each diff becomes a PlayerPlaytime keyed by the person's canonical player_id, so
# the unified aggregator can merge it with the same person's League playtime.
#
# The snapshot table is keyed by steam_id (Steam's own natural key); player_id is the
# cross-source identity applied here at the leaderboard layer.
#
# All date math is Eastern time so the "day" boundary matches when the Lambda fires
# (9 AM ET); UTC would split sessions across two days.

import logging
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from src.config import PLAYERS

_ET = ZoneInfo("America/New_York")
from src.models import PlayerPlaytime
from src.steam_api import get_game_art, get_owned_games
from src.steam_snapshot import save_snapshot, load_snapshot, delete_snapshots_before

logger = logging.getLogger(__name__)


def _steam_players():
    # Roster rows tracked on Steam (those carrying at least one steam_ids entry).
    return [p for p in PLAYERS if p.get("steam_ids")]


def _date_str(d):
    return d.strftime("%Y-%m-%d")


def _week_start(today):
    # The previous Sunday (7 days back when today is Sunday). The recap posts on
    # Sunday, so diffing against last Sunday's snapshot covers the full Sunday-to-
    # Sunday week; anchoring on Monday silently dropped the Sunday -> Monday day.
    return today - timedelta(days=(today.weekday() + 1) % 7 or 7)


def _game_deltas(today_games, yesterday_games):
    # Minutes each game gained since the reference snapshot. New games (absent from
    # the reference) count their full playtime. Non-positive deltas are dropped —
    # a game shouldn't shrink, but guard against API weirdness / replaced accounts.
    deltas = {}
    for game, minutes in today_games.items():
        prev = int(yesterday_games.get(game, 0))
        delta = int(minutes) - prev
        if delta > 0:
            deltas[game] = delta
    return deltas


def _playtime_from_deltas(player_id, name, appid_deltas, appid_names, appid_icons):
    # Convert a {appid: minutes} delta map into a PlayerPlaytime with display names.
    names = {appid: appid_names.get(appid, f"appid_{appid}") for appid in appid_deltas}
    return PlayerPlaytime(
        person_id=player_id,
        display_name=name,
        games={names[appid]: m / 60 for appid, m in appid_deltas.items()},
        icons={names[appid]: appid_icons[appid] for appid in appid_deltas if appid in appid_icons},
    )


def _earliest(captured_ats):
    # Parse ISO-8601 capture timestamps and return the earliest as a datetime, or
    # None if none are present (e.g. pre-existing snapshots saved before captured_at
    # was added). The earliest reference is the true start of the diff window.
    # Re-attach the ET zone so the label renders "EDT"/"EST" (fromisoformat yields a
    # bare UTC offset otherwise).
    times = [datetime.fromisoformat(c).astimezone(_ET) for c in captured_ats if c]
    return min(times) if times else None


def _week_reference(today, steam_id):
    # The snapshot the weekly delta diffs against: the previous Sunday's, or, if that
    # one is missing (a failed run, or the first week after the anchor moved from
    # Monday), the earliest snapshot after it. Its captured_at labels the window, so a
    # fallback shows up as a shorter week rather than being misreported. Never returns
    # today's snapshot (that would make the delta empty).
    day = _week_start(today)
    while day < today:
        snap = load_snapshot(_date_str(day), steam_id)
        if snap:
            return snap
        day += timedelta(days=1)
    return None


def collect(now, dry_run=False):
    # Single pass over every Steam-tracked player: fetch, snapshot, and compute both
    # the daily and weekly delta in one loop so we only hit the Steam API once per run.
    # `now` is the posting-time datetime; today's snapshot is taken now and diffed
    # against the reference snapshot (yesterday's for daily, last Sunday's for weekly).
    #
    # Returns (daily, weekly, daily_since, weekly_since) where the *_since values are
    # the actual capture times of the reference snapshots — the true window starts —
    # or None if those snapshots predate captured_at (first run after this change).
    #
    # dry_run reads everything as usual but never saves or deletes a snapshot.
    today = now.date()
    yesterday = today - timedelta(days=1)
    today_key = _date_str(today)
    yesterday_key = _date_str(yesterday)
    now_iso = now.isoformat()

    logger.info(f"Collecting Steam playtime for {today}")
    daily = []
    weekly = []
    daily_ref_times = []   # captured_at of every yesterday snapshot we diffed against
    played = {}            # {display_name: appid} of every game on either board
    weekly_ref_times = []  # captured_at of every week-start snapshot we diffed against

    for player in _steam_players():
        steam_ids = player["steam_ids"]
        primary_id = steam_ids[0]  # DynamoDB snapshot key — see PLAYERS comment in config.py
        player_id = player["player_id"]
        name = player["name"]

        # Fetch all accounts and merge into one game map. We must have a complete
        # picture before writing anything: a partial merge (one account missing)
        # would undercount today's snapshot, and the next run would then diff the
        # recovered account's full lifetime playtime as "one day's hours". So if
        # any account is unreachable we skip the player entirely for this run.
        merged_games = {}
        merged_names = {}
        merged_icons = {}
        all_fetched = True
        for steam_id in steam_ids:
            result = get_owned_games(steam_id)
            if result is None:
                logger.warning(f"Skipping {name} ({steam_id}): no games visible — skipping all accounts to avoid partial snapshot")
                all_fetched = False
                time.sleep(1)
                break
            games, names, icons = result
            for appid, minutes in games.items():
                merged_games[appid] = merged_games.get(appid, 0) + minutes
            merged_names.update(names)
            merged_icons.update(icons)
            time.sleep(1)

        if not all_fetched:
            continue

        # Always persist today's merged snapshot under the primary steam_id.
        if not dry_run:
            save_snapshot(today_key, primary_id, name, merged_games, now_iso)
            logger.debug(f"Saved merged snapshot for {name} ({len(steam_ids)} account(s)): {len(merged_games)} games")

        yesterday_snap = load_snapshot(yesterday_key, primary_id)
        if yesterday_snap:
            daily_ref_times.append(yesterday_snap.get("captured_at"))
            deltas = _game_deltas(merged_games, yesterday_snap.get("games", {}))
            if deltas:
                played.update({merged_names.get(a, f"appid_{a}"): a for a in deltas})
                daily.append(_playtime_from_deltas(player_id, name, deltas, merged_names, merged_icons))
                logger.info(f"{name}: {sum(deltas.values()) / 60:.1f} hrs today ({len(deltas)} games)")

        # Weekly delta vs the previous Sunday's snapshot (see _week_reference).
        week_snap = _week_reference(today, primary_id)
        if week_snap:
            weekly_ref_times.append(week_snap.get("captured_at"))
            week_deltas = _game_deltas(merged_games, week_snap.get("games", {}))
            if week_deltas:
                played.update({merged_names.get(a, f"appid_{a}"): a for a in week_deltas})
                weekly.append(_playtime_from_deltas(player_id, name, week_deltas, merged_names, merged_icons))
                logger.info(f"{name}: {sum(week_deltas.values()) / 60:.1f} hrs this week")

    # Swap the 32px icons for box art where Steam has it; the icon stays as the fallback.
    art = get_game_art(set(played.values()))
    for row in daily + weekly:
        row.icons.update({game: art[played[game]] for game in row.games if played[game] in art})

    # Sunday cleanup: once the recap's delta is computed, drop older snapshots
    # (today's is preserved as the anchor for the new week). One call per player — the
    # merged snapshot lives under the primary steam_id.
    if today.weekday() == 6 and not dry_run:
        logger.info("Sunday cleanup: deleting Steam snapshots before today")
        for player in _steam_players():
            delete_snapshots_before(today_key, player["steam_ids"][0])

    return daily, weekly, _earliest(daily_ref_times), _earliest(weekly_ref_times)
