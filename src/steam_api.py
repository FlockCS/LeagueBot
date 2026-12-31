import json
import logging
import boto3
import requests
from src.config import (
    STEAM_API_URL, STEAM_ICON_URL, STEAM_OWNED_GAMES_URL, STEAM_STORE_ASSETS_URL, STEAM_STORE_ITEMS_URL,
)

logger = logging.getLogger(__name__)

# Pull the Steam API key from AWS Parameter Store at import time so we don't have
# to hit SSM on every request. WithDecryption=True is required for SecureString params.
_ssm = boto3.client("ssm", region_name="us-east-1")
_api_key = _ssm.get_parameter(Name="/leaguebot/steam-api-key", WithDecryption=True)["Parameter"]["Value"]


def get_player_status(steam_id):
    # Returns {name, game} dict, where `game` is what they're currently playing
    # (or None if offline / not in a game). Not used by the leaderboard anymore
    # (display names come from the config roster) — kept as a utility for a future
    # "who is playing what right now" feature.
    res = requests.get(STEAM_API_URL, params={
        "key": _api_key,
        "steamids": steam_id,
    })
    if res.status_code != 200:
        logger.error(f"Failed to fetch status for {steam_id}: HTTP {res.status_code}")
        return None

    players = res.json().get("response", {}).get("players", [])
    if not players:
        logger.warning(f"No player data found for {steam_id}")
        return None

    player = players[0]
    logger.debug(f"Fetched status for {player['personaname']} ({steam_id})")
    return {
        "name": player["personaname"],
        "game": player.get("gameextrainfo"),
    }


def get_owned_games(steam_id):
    # Returns ({appid_str: lifetime_minutes}, {appid_str: display_name},
    # {appid_str: icon_url}; games without an icon are left out of the last), or None if
    # the profile is private or the request fails. Keyed by appid (not name) so diffs
    # survive game renames on the Steam store — appids are permanent, names are not.
    # (A rename like "The Witcher 3: Wild Hunt" → "...Complete Edition" would otherwise
    # show the game's full lifetime hours as one day's playtime on the rename date.)
    res = requests.get(STEAM_OWNED_GAMES_URL, params={
        "key": _api_key,
        "steamid": steam_id,
        "include_appinfo": 1,             # Required to get the game's name alongside appid.
        "include_played_free_games": 1,   # Counts free-to-play games like CS2, Dota 2.
        "format": "json",
    })
    if res.status_code != 200:
        logger.error(f"Failed to fetch owned games for {steam_id}: HTTP {res.status_code}")
        return None

    # If the profile is private, the API returns {} instead of {games: [...]} —
    # this is the one case we can't recover from without the user changing their privacy settings.
    games = res.json().get("response", {}).get("games")
    if games is None:
        logger.warning(f"No games visible for {steam_id} (profile may be private)")
        return None

    # Filter out games with 0 playtime to keep DynamoDB items small.
    playtime = {}
    names = {}
    icons = {}
    for g in games:
        minutes = g.get("playtime_forever", 0)
        if minutes <= 0:
            continue
        appid = str(g["appid"])
        names[appid] = g.get("name") or f"appid_{appid}"
        playtime[appid] = minutes
        if g.get("img_icon_url"):
            icons[appid] = STEAM_ICON_URL.format(appid=appid, icon=g["img_icon_url"])
    logger.debug(f"Fetched {len(playtime)} games for {steam_id}")
    return playtime, names, icons


def get_game_art(appids):
    # Returns {appid_str: image_url} with each game's landscape store art, in one request.
    # Art is decoration, so any failure just means fewer (or no) entries, never an error:
    # delisted games have none, and callers fall back to the small icon.
    if not appids:
        return {}
    query = {
        "ids": [{"appid": int(appid)} for appid in sorted(appids)],
        "context": {"language": "english", "country_code": "US"},
        "data_request": {"include_assets": True},
    }
    art = {}
    try:
        res = requests.get(STEAM_STORE_ITEMS_URL, params={"input_json": json.dumps(query)}, timeout=10)
        res.raise_for_status()
        for item in res.json()["response"].get("store_items", []):
            assets = item.get("assets") or {}
            path, filename = assets.get("asset_url_format", ""), assets.get("main_capsule") or assets.get("header")
            if filename and "${FILENAME}" in path:
                art[str(item["appid"])] = STEAM_STORE_ASSETS_URL + path.replace("${FILENAME}", filename)
    except Exception as e:
        logger.warning(f"Could not fetch game art: {e}")
    missing = sorted(set(appids) - set(art))
    if missing:
        logger.warning(f"No landscape art for {len(missing)} of {len(appids)} games, using icons: {missing}")
    return art
