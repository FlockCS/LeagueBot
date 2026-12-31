# TEMPORARY diagnostic: counts only (logs are public), posts and saves nothing.
import os, sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["STEAM_TABLE_NAME"] = "leaguebot-steam-snapshots"
os.environ["RIOT_TABLE_NAME"] = "leaguebot-riot-playtime"
import src.discord, src.riot_api, src.steam_api
from scripts.post_test_leaderboard import mask_secrets
from src import unified_leaderboard as u
from src.sources import riot, steam
mask_secrets()
now = datetime.now(ZoneInfo("America/New_York"))
raw = {}
def spy(mod, key):
    real = mod.collect
    def wrapped(*a, **k):
        out = real(*a, **k); raw[key] = out[0]; return out
    mod.collect = wrapped
spy(steam, "steam"); spy(riot, "riot")
real_load = steam.load_snapshot; y = str(now.date() - timedelta(days=1)); snaps = []
def load(d, s):
    r = real_load(d, s)
    if d == y: snaps.append(bool(r))
    return r
steam.load_snapshot = load
posts = []
src.discord._post = lambda content, embeds=None: posts.append(len(embeds or []))
daily, _, start, _, resetting = u.build(now, dry_run=True)
games = u.group_by_game(daily)
src.discord.send_leaderboard(games, "daily", start, now, test=True)
print("window", start, "->", now, "resetting", resetting)
print("steam players tracked", len(steam._steam_players()), "| reachable", len(snaps), "| with yesterday's snapshot", sum(snaps))
print("players with playtime: steam", len(raw["steam"]), "riot", len(raw["riot"]), "| after merge and 24h check", len(daily))
found = {g for rows in raw.values() for r in rows for g in r.games}
print("distinct games found by sources", len(found), "| after grouping", len(games), "| cards per message", posts)
