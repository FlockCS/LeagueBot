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


class TestSendLeaderboard:
    @patch("src.discord.requests.post")
    def test_daily_renders_every_game_with_per_player_breakdown(self, mock_post):
        mock_post.return_value = MagicMock(raise_for_status=lambda: None)
        rows = [
            GamePlaytime("League of Legends", [("Veesh", 4.0), ("Manish", 2.2)]),
            GamePlaytime("Dota 2", [("Manish", 3.1)]),
            GamePlaytime("Apex Legends", [("Chris", 1.0)]),
            GamePlaytime("Celeste", [("Will", 0.5)]),
        ]
        send_leaderboard(rows, "daily", DAILY_START, WED)

        mock_post.assert_called_once()
        assert mock_post.call_args[1]["json"]["content"] == (
            "**🎮 What We Played Today:**\n"
            "_May 12 10:00 AM EDT → May 13 10:00 AM EDT_\n\n"
            "🥇 **League of Legends** — 6.2 hrs\n   • Veesh — 4.0 hrs\n   • Manish — 2.2 hrs\n\n"
            "🥈 **Dota 2** — 3.1 hrs\n   • Manish — 3.1 hrs\n\n"
            "🥉 **Apex Legends** — 1.0 hrs\n   • Chris — 1.0 hrs\n\n"
            "**Celeste** — 0.5 hrs\n   • Will — 0.5 hrs"   # listed, just without a medal
        )

    @patch("src.discord.requests.post")
    def test_weekly_uses_weekly_header(self, mock_post):
        mock_post.return_value = MagicMock(raise_for_status=lambda: None)
        send_leaderboard([GamePlaytime("Dota 2", [("Veesh", 20.0)])], "weekly", WEEKLY_START, SUN)

        payload = mock_post.call_args[1]["json"]["content"]
        assert "Weekly Recap" in payload
        assert "What We Played Today" not in payload
        assert "20.0 hrs" in payload

    @patch("src.discord.requests.post")
    def test_a_few_minutes_is_not_shown_as_zero(self, mock_post):
        mock_post.return_value = MagicMock(raise_for_status=lambda: None)
        send_leaderboard([GamePlaytime("Celeste", [("Daksh", 1 / 60)])], "daily", DAILY_START, WED)

        payload = mock_post.call_args[1]["json"]["content"]
        assert "Daksh — <0.1 hrs" in payload
        assert "0.0 hrs" not in payload

    @patch("src.discord.requests.post")
    def test_long_board_splits_between_games_under_discord_limit(self, mock_post):
        mock_post.return_value = MagicMock(raise_for_status=lambda: None)
        rows = [GamePlaytime(f"Game number {i:03}", [("Veesh", 2.0), ("Manish", 1.0)]) for i in range(80)]
        send_leaderboard(rows, "weekly", WEEKLY_START, SUN)

        messages = [c[1]["json"]["content"] for c in mock_post.call_args_list]
        assert len(messages) > 1
        assert all(len(m) <= 2000 for m in messages)
        assert sum("Weekly Recap" in m for m in messages) == 1
        # Nothing lost or reordered, and no game is separated from its players.
        blocks = "\n\n".join(messages).split("\n\n")[1:]
        assert len(blocks) == 80
        for i, block in enumerate(blocks):
            assert f"Game number {i:03}" in block
            assert "Veesh" in block and "Manish" in block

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
