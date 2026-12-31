from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch, MagicMock
from src.discord import _TEXT_PX, _TITLE_PX, _px, send_leaderboard, send_notice
from src.models import GamePlaytime

_ET = ZoneInfo("America/New_York")
WED = datetime(2026, 5, 13, 10, 0, tzinfo=_ET)   # Wednesday 10 AM ET (this post)
SUN = datetime(2026, 5, 17, 10, 0, tzinfo=_ET)   # Sunday 10 AM ET (this post)
DAILY_START = WED - timedelta(days=1)            # previous post/snapshot time
WEEKLY_START = datetime(2026, 5, 10, 10, 0, tzinfo=_ET)  # previous Sunday's snapshot time


def _payloads(mock_post):
    return [c[1]["json"] for c in mock_post.call_args_list]


def _unpadded(embed):
    return embed["description"].translate({0x2002: None, 0x2006: None, 0x2800: None})


def _card_px(embed):
    blanks = {"\u2002": _TEXT_PX / 2, "\u2006": _TEXT_PX / 6, "\u2800": 0}
    lines = [
        sum(blanks[c] if c in blanks else _px(c, _TEXT_PX) for c in line)
        for line in embed["description"].split("\n")
    ]
    return max(lines + [_px(line, _TITLE_PX) for line in embed["title"].split("\n")])


def _wrapped_title(row, mock_post):
    mock_post.reset_mock()
    send_leaderboard([row], "daily", DAILY_START, WED)
    return _payloads(mock_post)[0]["embeds"][0]["title"]


class TestSendLeaderboard:
    @patch("src.discord.requests.post")
    def test_daily_shows_every_game_as_a_card_with_art_and_players(self, mock_post):
        rows = [
            GamePlaytime("League of Legends", [("Veesh", 4.0), ("Manish", 2.2)], "https://x/lol.png"),
            GamePlaytime("Dota 2", [("Manish", 3.1)], "https://x/dota.jpg"),
            GamePlaytime("Apex Legends", [("Chris", 1.0)]),   # no known art
            GamePlaytime("Celeste", [("Will", 0.5)]),         # numbered after the medals
        ]
        send_leaderboard(rows, "daily", DAILY_START, WED)

        [payload] = _payloads(mock_post)
        assert payload["content"] == (
            "**🎮 What We Played Today:**\n_May 12 10:00 AM EDT → May 13 10:00 AM EDT_"
        )
        assert [(e["title"], _unpadded(e), e.get("thumbnail")) for e in payload["embeds"]] == [
            ("🥇 League of Legends", "6.2 hrs total\n• Veesh — 4.0 hrs\n• Manish — 2.2 hrs", {"url": "https://x/lol.png"}),
            ("🥈 Dota 2", "3.1 hrs total\n• Manish — 3.1 hrs", {"url": "https://x/dota.jpg"}),
            ("🥉 Apex Legends", "1.0 hrs total\n• Chris — 1.0 hrs", None),
            ("4. Celeste", "0.5 hrs total\n• Will — 0.5 hrs", None),
        ]

    @patch("src.discord.requests.post")
    def test_every_card_is_padded_to_the_longest_line(self, mock_post):
        rows = [
            GamePlaytime("Celeste", [("Will", 1.0)]),
            GamePlaytime("Red Dead Redemption", [("Will", 1.0)]),
            GamePlaytime("The Witcher 3: Wild Hunt - Complete Edition", [("Will", 1.0)]),
            GamePlaytime("Go", [("Somebody with a long name", 1.0)]),
        ]
        for board in (rows[:2], rows, rows[::3]):
            mock_post.reset_mock()
            send_leaderboard(board, "daily", DAILY_START, WED)
            widths = [_card_px(e) for e in _payloads(mock_post)[0]["embeds"]]
            assert max(widths) - min(widths) < 3   # under one of the smallest blanks

        assert "\n" in _wrapped_title(rows[2], mock_post)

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
        assert _unpadded(_payloads(mock_post)[0]["embeds"][0]) == "<0.1 hrs total\n• Daksh — <0.1 hrs"

    @patch("src.discord.requests.post")
    def test_more_than_ten_games_continue_in_further_messages(self, mock_post):
        rows = [GamePlaytime(f"Game {i:02}", [("Veesh", 1.0)]) for i in range(23)]
        send_leaderboard(rows, "weekly", WEEKLY_START, SUN, test=True)

        payloads = _payloads(mock_post)
        assert [len(p["embeds"]) for p in payloads] == [10, 10, 3]
        assert ["Weekly Recap" in p["content"] for p in payloads] == [True, False, False]
        assert all("TESTING" in p["content"] for p in payloads)
        names = [e["title"] for p in payloads for e in p["embeds"]]
        assert all(f"Game {i:02}" in name for i, name in enumerate(names))
        assert names[10].startswith("11. ")   # numbering carries on across messages

    @patch("src.discord.requests.post")
    def test_stays_under_discord_character_limits(self, mock_post):
        crowd = [(f"Player with a long name {i}", 1.0) for i in range(30)]
        rows = [GamePlaytime("G" * 300, crowd) for _ in range(10)]
        send_leaderboard(rows, "weekly", WEEKLY_START, SUN)

        payloads = _payloads(mock_post)
        assert sum(len(p["embeds"]) for p in payloads) == 10
        for p in payloads:
            assert sum(len(e["title"]) + len(e["description"]) for e in p["embeds"]) <= 6000
            for e in p["embeds"]:
                assert len(e["title"]) <= 256
                assert "30.0 hrs total" in e["description"]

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
