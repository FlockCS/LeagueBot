# Test mode end to end: real handler, aggregator and sources, with only the external
# edges (Steam, Riot, DynamoDB tables, Discord) faked. Nothing may be written.
from unittest.mock import MagicMock, patch
import pytest
from freezegun import freeze_time
from src.handler import handler

ROSTER = [{
    "player_id": "veesh", "name": "Veesh", "steam_ids": ["100"],
    "riot": {"game_name": "Veesh", "tag_line": "5030"},
}]
WED = "2026-05-13 16:00:00"  # noon ET, after that day's real run
SUN = "2026-05-17 12:00:00"  # 8 AM ET, before the recap; real runs clean up Steam today
MON = "2026-05-18 16:00:00"  # real runs clean up League records today


@pytest.fixture
def world():
    steam_table, riot_table, post = MagicMock(), MagicMock(), MagicMock()
    # Every earlier Steam snapshot: 60 minutes of Dota 2.
    steam_table.get_item.return_value = {
        "Item": {"games": {"570": 60}, "captured_at": "2026-05-12T09:00:00-04:00"}
    }
    riot_table.query.return_value = {"Items": [
        {"player_id": "veesh", "date": "2026-05-12", "hours": 3.0},
        {"player_id": "veesh", "date": "2026-05-13", "hours": 1.0},  # Wednesday's real run
    ]}
    with patch("src.steam_snapshot._table", steam_table), \
         patch("src.riot_snapshot._table", riot_table), \
         patch("src.discord._post", post), \
         patch("src.sources.steam.PLAYERS", ROSTER), \
         patch("src.sources.riot.PLAYERS", ROSTER), \
         patch("src.sources.steam.get_owned_games", return_value=({"570": 180}, {"570": "Dota 2"}, {"570": "https://x/dota.jpg"})), \
         patch("src.sources.steam.get_game_art", return_value={"570": "https://x/dota-art.jpg"}), \
         patch("src.sources.riot.get_puuid", return_value="puuid"), \
         patch("src.sources.riot.calculate_hours", return_value=1.5), \
         patch("src.cards.requests.get", side_effect=ConnectionError("offline")), \
         patch("time.sleep"):
        yield steam_table, riot_table, post


def _writes(table):
    return [c for c in table.method_calls if c[0] not in ("get_item", "query")]


@pytest.mark.parametrize("moment", [WED, SUN, MON])
def test_test_run_posts_labelled_board_and_writes_nothing(world, moment):
    steam_table, riot_table, post = world
    with freeze_time(moment):
        handler({"test": True, "weekly": True}, None)

    assert _writes(steam_table) == []
    assert _writes(riot_table) == []
    assert post.call_count == 2  # daily + weekly
    for call in post.call_args_list:
        assert "TESTING" in call.args[0]
        assert "Dota 2" in str(call.args)


@pytest.mark.parametrize("moment", [WED, SUN, MON])
def test_scheduled_run_still_writes_and_is_unlabelled(world, moment):
    steam_table, riot_table, post = world
    with freeze_time(moment):
        handler({"source": "aws.events"}, None)

    assert _writes(steam_table)
    assert _writes(riot_table)
    assert all("TESTING" not in call.args[0] for call in post.call_args_list)


def test_weekly_counts_live_hours_instead_of_todays_older_record(world):
    _steam, _riot, post = world
    with freeze_time(WED):
        handler({"test": True, "weekly": True}, None)

    # 3.0 from Tuesday + 1.5 live today, not + the 1.0 saved by the real run as well.
    assert "4.5 hrs" in str(post.call_args_list[1].args)


def test_box_art_replaces_the_small_icon(world):
    with freeze_time(WED), patch("src.discord.render_card", return_value=b"png") as render:
        handler({"test": True}, None)
    images = {call.args[1].game: call.args[1].image_url for call in render.call_args_list}
    assert images["Dota 2"] == "https://x/dota-art.jpg"


def test_weekly_is_opt_in_on_weekdays(world):
    _steam, _riot, post = world
    with freeze_time(WED):
        handler({"test": True}, None)
    assert post.call_count == 1


def test_no_baseline_posts_nothing(world):
    steam_table, _riot, post = world
    steam_table.get_item.return_value = {}
    with freeze_time(WED):
        result = handler({"test": True}, None)
    post.assert_not_called()
    assert "nothing posted" in result["body"]
