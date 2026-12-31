from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch, MagicMock
from src.discord import send_leaderboard, send_notice
from src.models import GamePlaytime

_ET = ZoneInfo("America/New_York")
WED = datetime(2026, 5, 13, 10, 0, tzinfo=_ET)   # Wednesday 10 AM ET (this post)
SUN = datetime(2026, 5, 17, 10, 0, tzinfo=_ET)   # Sunday 10 AM ET (this post)
DAILY_START = WED - timedelta(days=1)            # previous post/snapshot time
WEEKLY_START = datetime(2026, 5, 10, 10, 0, tzinfo=_ET)  # previous Sunday's snapshot time


def _payloads(mock_post):
    return [c[1]["json"] for c in mock_post.call_args_list]


class TestSendLeaderboard:
    @patch("src.discord.requests.post")
    def test_daily_shows_every_game_as_a_card_with_icon_and_players(self, mock_post):
        rows = [
            GamePlaytime("League of Legends", [("Veesh", 4.0), ("Manish", 2.2)], "https://x/lol.png"),
            GamePlaytime("Dota 2", [("Manish", 3.1)], "https://x/dota.jpg"),
            GamePlaytime("Apex Legends", [("Chris", 1.0)]),   # no known icon
            GamePlaytime("Celeste", [("Will", 0.5)]),         # listed, just without a medal
        ]
        send_leaderboard(rows, "daily", DAILY_START, WED)

        assert _payloads(mock_post) == [{
            "content": "**🎮 What We Played Today:**\n_May 12 10:00 AM EDT → May 13 10:00 AM EDT_",
            "embeds": [
                {"author": {"name": "🥇 League of Legends — 6.2 hrs", "icon_url": "https://x/lol.png"},
                 "description": "• Veesh — 4.0 hrs\n• Manish — 2.2 hrs"},
                {"author": {"name": "🥈 Dota 2 — 3.1 hrs", "icon_url": "https://x/dota.jpg"},
                 "description": "• Manish — 3.1 hrs"},
                {"author": {"name": "🥉 Apex Legends — 1.0 hrs"}, "description": "• Chris — 1.0 hrs"},
                {"author": {"name": "Celeste — 0.5 hrs"}, "description": "• Will — 0.5 hrs"},
            ],
        }]

    @patch("src.discord.requests.post")
    def test_weekly_uses_weekly_header(self, mock_post):
        send_leaderboard([GamePlaytime("Dota 2", [("Veesh", 20.0)])], "weekly", WEEKLY_START, SUN)

        payload = _payloads(mock_post)[0]
        assert "Weekly Recap" in payload["content"]
        assert "What We Played Today" not in payload["content"]
        assert "20.0 hrs" in payload["embeds"][0]["description"]

    @patch("src.discord.requests.post")
    def test_a_few_minutes_is_not_shown_as_zero(self, mock_post):
        send_leaderboard([GamePlaytime("Celeste", [("Daksh", 1 / 60)])], "daily", DAILY_START, WED)
        assert _payloads(mock_post)[0]["embeds"][0]["description"] == "• Daksh — <0.1 hrs"

    @patch("src.discord.requests.post")
    def test_more_than_ten_games_continue_in_further_messages(self, mock_post):
        rows = [GamePlaytime(f"Game {i:02}", [("Veesh", 1.0)]) for i in range(23)]
        send_leaderboard(rows, "weekly", WEEKLY_START, SUN, test=True)

        payloads = _payloads(mock_post)
        assert [len(p["embeds"]) for p in payloads] == [10, 10, 3]
        assert ["Weekly Recap" in p["content"] for p in payloads] == [True, False, False]
        assert all("TESTING" in p["content"] for p in payloads)
        names = [e["author"]["name"] for p in payloads for e in p["embeds"]]
        assert all(f"Game {i:02}" in name for i, name in enumerate(names))

    @patch("src.discord.requests.post")
    def test_stays_under_discord_character_limits(self, mock_post):
        crowd = [(f"Player with a long name {i}", 1.0) for i in range(30)]
        rows = [GamePlaytime("G" * 300, crowd) for _ in range(10)]
        send_leaderboard(rows, "weekly", WEEKLY_START, SUN)

        payloads = _payloads(mock_post)
        assert sum(len(p["embeds"]) for p in payloads) == 10
        for p in payloads:
            assert sum(len(e["author"]["name"]) + len(e["description"]) for e in p["embeds"]) <= 6000
            for e in p["embeds"]:
                assert len(e["author"]["name"]) <= 256
                assert e["author"]["name"].endswith("30.0 hrs")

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
