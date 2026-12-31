from unittest.mock import patch, MagicMock
from src.steam_api import get_game_art, get_owned_games, get_player_status


class TestGetPlayerStatus:
    @patch("src.steam_api.requests.get")
    def test_success(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200,
            json=lambda: {"response": {"players": [{"personaname": "Donkey", "gameextrainfo": "Counter-Strike 2"}]}},
        )
        result = get_player_status("76561198000000000")
        assert result == {"name": "Donkey", "game": "Counter-Strike 2"}

    @patch("src.steam_api.requests.get")
    def test_not_in_game_returns_none_for_game(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200,
            json=lambda: {"response": {"players": [{"personaname": "Donkey"}]}},
        )
        result = get_player_status("76561198000000000")
        assert result["name"] == "Donkey"
        assert result["game"] is None

    @patch("src.steam_api.requests.get")
    def test_http_failure_returns_none(self, mock_get):
        mock_get.return_value = MagicMock(status_code=500)
        assert get_player_status("76561198000000000") is None

    @patch("src.steam_api.requests.get")
    def test_empty_players_returns_none(self, mock_get):
        mock_get.return_value = MagicMock(
            status_code=200,
            json=lambda: {"response": {"players": []}},
        )
        assert get_player_status("76561198000000000") is None


class TestGetOwnedGames:
    @patch("src.steam_api.requests.get")
    def test_success_and_filters_zero_playtime(self, mock_get):
        # Games with 0 playtime should be excluded to keep DynamoDB items small.
        # Return is (playtime, names, icons) — keyed by appid so diffs
        # survive game renames on the Steam store.
        mock_get.return_value = MagicMock(
            status_code=200,
            json=lambda: {"response": {"games": [
                {"appid": 730,  "name": "Counter-Strike 2", "playtime_forever": 1234, "img_icon_url": "abc123"},
                {"appid": 9999, "name": "Unplayed Game",    "playtime_forever": 0},
                {"appid": 570,  "name": "Dota 2",           "playtime_forever": 500},
            ]}},
        )
        playtime, names, icons = get_owned_games("76561198000000000")
        assert playtime == {"730": 1234, "570": 500}
        assert names == {"730": "Counter-Strike 2", "570": "Dota 2"}
        assert "9999" not in playtime
        # Dota 2 has no icon in the response, so it's simply left out.
        assert icons == {
            "730": "https://media.steampowered.com/steamcommunity/public/images/apps/730/abc123.jpg"
        }

    @patch("src.steam_api.requests.get")
    def test_private_profile_returns_none(self, mock_get):
        # Private Steam profiles return an empty response dict — no "games" key.
        mock_get.return_value = MagicMock(
            status_code=200,
            json=lambda: {"response": {}},
        )
        assert get_owned_games("76561198000000000") is None

    @patch("src.steam_api.requests.get")
    def test_http_failure_returns_none(self, mock_get):
        mock_get.return_value = MagicMock(status_code=403)
        assert get_owned_games("76561198000000000") is None


class TestGetGameArt:
    @patch("src.steam_api.requests.get")
    def test_builds_urls_and_skips_games_without_art(self, mock_get):
        mock_get.return_value.json.return_value = {"response": {"store_items": [
            {"appid": 730, "assets": {"asset_url_format": "steam/apps/730/${FILENAME}?t=1",
                                      "library_hero": "abc/library_hero.jpg", "header": "header.jpg"}},
            {"appid": 570, "assets": {"asset_url_format": "steam/apps/570/${FILENAME}?t=2", "header": "header.jpg"}},
            {"appid": 0, "success": 15},   # delisted / unknown to the store
        ]}}
        assert get_game_art({"730", "570", "999"}) == {
            "730": "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/730/abc/library_hero.jpg?t=1",
            "570": "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/570/header.jpg?t=2",
        }
        assert mock_get.call_count == 1

    @patch("src.steam_api.requests.get", side_effect=ConnectionError("down"))
    def test_failure_returns_nothing_instead_of_raising(self, _mock_get):
        assert get_game_art({"730"}) == {}

    @patch("src.steam_api.requests.get")
    def test_no_games_makes_no_request(self, mock_get):
        assert get_game_art(set()) == {}
        mock_get.assert_not_called()
