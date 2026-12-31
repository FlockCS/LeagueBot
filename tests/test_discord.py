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


def _messages(mock_post):
    # [(text above the cards, [text of each card])] for every message sent.
    out = []
    for call in mock_post.call_args_list:
        parts = call[1]["json"]["components"]
        out.append((
            "".join(p["content"] for p in parts if p["type"] == 10),
            [p["components"][-1]["content"] for p in parts if p["type"] == 17],
        ))
    return out


class TestSendLeaderboard:
    @patch("src.discord.requests.post")
    def test_daily_shows_every_game_as_a_card_with_banner_on_top(self, mock_post):
        rows = [
            GamePlaytime("League of Legends", [("Veesh", 4.0), ("Manish", 2.2)], "https://x/lol.png?t=1"),
            GamePlaytime("Dota 2", [("Manish", 3.1)]),       # no known banner
            GamePlaytime("Apex Legends", [("Chris", 1.0)]),
            GamePlaytime("Celeste", [("Will", 1 / 60)]),     # numbered after the medals
        ]
        send_leaderboard(rows, "daily", DAILY_START, WED)

        small_banner = (
            "https://wsrv.nl/?url=https%3A%2F%2Fx%2Flol.png%3Ft%3D1"
            "&w=280&h=45&fit=cover&a=attention&q=90"
        )

        def text_only(text):
            return {"type": 17, "components": [{"type": 10, "content": text}]}

        assert mock_post.call_args[1] == {"params": {"with_components": "true"}, "json": {
            "flags": 32768,
            "components": [
                {"type": 10, "content":
                    "**🎮 What We Played Today:**\n_May 12 10:00 AM EDT → May 13 10:00 AM EDT_"},
                {"type": 17, "components": [
                    {"type": 12, "items": [
                        {"media": {"url": small_banner}, "description": "League of Legends"}]},
                    {"type": 10, "content":
                        "**🥇 League of Legends**\n6.2 hrs total\n• Veesh — 4.0 hrs\n• Manish — 2.2 hrs"},
                ]},
                text_only("**🥈 Dota 2**\n3.1 hrs total\n• Manish — 3.1 hrs"),
                text_only("**🥉 Apex Legends**\n1.0 hrs total\n• Chris — 1.0 hrs"),
                text_only("**4. Celeste**\n<0.1 hrs total\n• Will — <0.1 hrs"),
            ],
        }}

    @patch("src.discord.requests.post")
    def test_long_names_wrap_so_they_cannot_widen_the_card(self, mock_post):
        name = "The Witcher 3: Wild Hunt - Complete Edition"
        send_leaderboard([GamePlaytime(name, [("Will", 1.0)])], "daily", DAILY_START, WED)

        [(_text, [card])] = _messages(mock_post)
        names = [line for line in card.split("\n") if line.startswith("**")]
        assert names == ["**🥇 The Witcher 3: Wild Hunt**", "**- Complete Edition**"]

    @patch("src.discord.requests.post")
    def test_weekly_uses_weekly_header(self, mock_post):
        send_leaderboard([GamePlaytime("Dota 2", [("Veesh", 20.0)])], "weekly", WEEKLY_START, SUN)

        text, _cards = _messages(mock_post)[0]
        assert "Weekly Recap" in text
        assert "What We Played Today" not in text

    @patch("src.discord.requests.post")
    def test_long_lists_continue_in_further_messages(self, mock_post):
        rows = [GamePlaytime(f"Game {i:02}", [("Veesh", 1.0)], "https://x/a.jpg") for i in range(30)]
        send_leaderboard(rows, "weekly", WEEKLY_START, SUN, test=True)

        messages = _messages(mock_post)
        assert [len(cards) for _text, cards in messages] == [12, 12, 6]
        assert ["Weekly Recap" in text for text, _cards in messages] == [True, False, False]
        assert all("TESTING" in text for text, _cards in messages)
        cards = [card for _text, cards in messages for card in cards]
        assert all(f"Game {i:02}" in card for i, card in enumerate(cards))
        assert cards[12].startswith("**13. ")   # numbering carries on across messages
        for call in mock_post.call_args_list:
            parts = call[1]["json"]["components"]
            assert sum(1 + len(p.get("components", [])) for p in parts) <= 40

    @patch("src.discord.requests.post")
    def test_stays_under_discord_text_limit(self, mock_post):
        crowd = [(f"Player with a long name {i}", 1.0) for i in range(30)]
        send_leaderboard([GamePlaytime("G" * 100, crowd)] * 10, "weekly", WEEKLY_START, SUN, test=True)

        messages = _messages(mock_post)
        assert sum(len(cards) for _text, cards in messages) == 10
        assert all(len(text) + sum(map(len, cards)) <= 4000 for text, cards in messages)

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
