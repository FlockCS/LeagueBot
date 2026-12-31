import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch, MagicMock
import pytest
from src.discord import send_leaderboard, send_notice
from src.models import GamePlaytime

_ET = ZoneInfo("America/New_York")
WED = datetime(2026, 5, 13, 10, 0, tzinfo=_ET)   # Wednesday 10 AM ET (this post)
SUN = datetime(2026, 5, 17, 10, 0, tzinfo=_ET)   # Sunday 10 AM ET (this post)
DAILY_START = WED - timedelta(days=1)            # previous post/snapshot time
WEEKLY_START = datetime(2026, 5, 10, 10, 0, tzinfo=_ET)  # previous Sunday's snapshot time


@pytest.fixture(autouse=True)
def fake_cards():
    with patch("src.discord.render_card", side_effect=lambda rank, row: f"png {rank}".encode()):
        yield


def _messages(mock_post):
    # [(text, [alt text of each card])] for every message sent.
    out = []
    for call in mock_post.call_args_list:
        payload = json.loads(call[1]["data"]["payload_json"])
        text = "".join(c["content"] for c in payload["components"] if c["type"] == 10)
        out.append((text, [c["items"][0]["description"] for c in payload["components"] if c["type"] == 12]))
    return out


class TestSendLeaderboard:
    @patch("src.discord.requests.post")
    def test_daily_shows_every_game_as_its_own_card(self, mock_post):
        rows = [
            GamePlaytime("League of Legends", [("Veesh", 4.0), ("Manish", 2.2)]),
            GamePlaytime("Dota 2", [("Manish", 3.1)]),
            GamePlaytime("Apex Legends", [("Chris", 1.0)]),
            GamePlaytime("Celeste", [("Will", 1 / 60)]),
        ]
        send_leaderboard(rows, "daily", DAILY_START, WED)

        assert _messages(mock_post) == [(
            "**🎮 What We Played Today:**\n_May 12 10:00 AM EDT → May 13 10:00 AM EDT_",
            [
                "1. League of Legends, 6.2 hrs: Veesh 4.0 hrs, Manish 2.2 hrs",
                "2. Dota 2, 3.1 hrs: Manish 3.1 hrs",
                "3. Apex Legends, 1.0 hrs: Chris 1.0 hrs",
                "4. Celeste, <0.1 hrs: Will <0.1 hrs",
            ],
        )]

    @patch("src.discord.requests.post")
    def test_each_card_points_at_its_own_uploaded_image(self, mock_post):
        rows = [GamePlaytime(g, [("Veesh", 1.0)]) for g in "AB"]
        send_leaderboard(rows, "daily", DAILY_START, WED)

        kwargs = mock_post.call_args[1]
        assert kwargs["params"] == {"with_components": "true"}
        assert kwargs["files"] == {
            "files[0]": ("game0.png", b"png 0", "image/png"),
            "files[1]": ("game1.png", b"png 1", "image/png"),
        }
        payload = json.loads(kwargs["data"]["payload_json"])
        assert payload["flags"] == 32768
        assert [c["items"][0]["media"]["url"] for c in payload["components"][1:]] == [
            "attachment://game0.png", "attachment://game1.png",
        ]

    @patch("src.discord.requests.post")
    def test_weekly_uses_weekly_header(self, mock_post):
        send_leaderboard([GamePlaytime("Dota 2", [("Veesh", 20.0)])], "weekly", WEEKLY_START, SUN)

        text, _cards = _messages(mock_post)[0]
        assert "Weekly Recap" in text
        assert "What We Played Today" not in text

    @patch("src.discord.requests.post")
    def test_more_than_ten_games_continue_in_further_messages(self, mock_post):
        rows = [GamePlaytime(f"Game {i:02}", [("Veesh", 1.0)]) for i in range(23)]
        send_leaderboard(rows, "weekly", WEEKLY_START, SUN, test=True)

        messages = _messages(mock_post)
        assert [len(cards) for _text, cards in messages] == [10, 10, 3]
        assert ["Weekly Recap" in text for text, _cards in messages] == [True, False, False]
        assert all("TESTING" in text for text, _cards in messages)
        cards = [card for _text, cards in messages for card in cards]
        assert all(card.startswith(f"{i + 1}. Game {i:02},") for i, card in enumerate(cards))

    @patch("src.discord.requests.post")
    def test_empty_rows_skips_post(self, mock_post):
        send_leaderboard([], "daily", DAILY_START, WED)
        mock_post.assert_not_called()


class TestSendNotice:
    @patch("src.discord.requests.post")
    def test_posts_plain_message_without_leaderboard(self, mock_post):
        mock_post.return_value = MagicMock(raise_for_status=lambda: None)
        send_notice("Fixing things up")

        assert mock_post.call_args[1]["json"] == {"content": "Fixing things up"}
