from datetime import date, datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
import pytest
from src.sources.steam import _game_deltas, _week_start, collect

_ET = ZoneInfo("America/New_York")
WED = datetime(2026, 5, 13, 10, 0, tzinfo=_ET)   # Wednesday 10 AM ET
MON = datetime(2026, 5, 11, 10, 0, tzinfo=_ET)   # Monday 10 AM ET
SUN = datetime(2026, 5, 17, 10, 0, tzinfo=_ET)   # Sunday 10 AM ET (recap day)


@pytest.fixture(autouse=True)
def no_game_art():
    with patch("src.sources.steam.get_game_art", return_value={}):
        yield


class TestGameDeltas:
    def test_computes_per_game_delta(self):
        today = {"Counter-Strike 2": 1300, "Dota 2": 600}
        yesterday = {"Counter-Strike 2": 1100, "Dota 2": 580}
        result = _game_deltas(today, yesterday)
        assert result == {"Counter-Strike 2": 200, "Dota 2": 20}

    def test_new_game_counts_full_playtime(self):
        result = _game_deltas({"Apex Legends": 120}, {})
        assert result == {"Apex Legends": 120}

    def test_no_plays_returns_empty(self):
        games = {"Counter-Strike 2": 1000}
        assert _game_deltas(games, games) == {}

    def test_filters_negative_or_zero_deltas(self):
        today = {"Counter-Strike 2": 1000}
        yesterday = {"Counter-Strike 2": 1000, "Dota 2": 500}
        assert _game_deltas(today, yesterday) == {}


class TestWeekStart:
    def test_wednesday_returns_previous_sunday(self):
        assert _week_start(date(2026, 5, 13)) == date(2026, 5, 10)

    def test_monday_returns_yesterday(self):
        assert _week_start(date(2026, 5, 11)) == date(2026, 5, 10)

    def test_saturday_returns_previous_sunday(self):
        assert _week_start(date(2026, 5, 16)) == date(2026, 5, 10)

    def test_sunday_returns_previous_sunday_not_itself(self):
        # The recap runs on Sunday and must cover the full Sunday-to-Sunday week.
        assert _week_start(date(2026, 5, 17)) == date(2026, 5, 10)


class TestCollect:
    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_computes_daily_and_weekly_playtime(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        # Snapshots keyed by appid ("730"=CS2, "570"=Dota 2) so game renames don't corrupt diffs.
        mock_games.return_value = ({"730": 1300, "570": 600}, {"730": "Counter-Strike 2", "570": "Dota 2"}, {})

        # Reference snapshots carry the real capture time; the window starts should
        # reflect those, not an assumed 24h.
        yday_cap = datetime(2026, 5, 12, 9, 30, tzinfo=_ET)
        sun_cap = datetime(2026, 5, 10, 9, 15, tzinfo=_ET)

        def fake_load(date_key, steam_id):
            return {
                "2026-05-12": {"games": {"730": 1100, "570": 580}, "captured_at": yday_cap.isoformat()},
                "2026-05-10": {"games": {"730": 1000}, "captured_at": sun_cap.isoformat()},
            }.get(date_key)

        mock_load.side_effect = fake_load

        roster = [{"player_id": "donkey", "name": "Donkey", "steam_ids": ["100"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            daily, weekly, daily_since, weekly_since = collect(WED)  # a Wednesday

        # Daily: CS2 +200 min, Dota +20 min = 220 min = 3.667 hrs, keyed by player_id.
        assert len(daily) == 1
        assert daily[0].person_id == "donkey"
        assert daily[0].display_name == "Donkey"
        assert round(daily[0].total_hours, 2) == round(220 / 60, 2)
        assert round(daily[0].games["Counter-Strike 2"], 4) == round(200 / 60, 4)

        # Weekly: CS2 +300, Dota +600 vs last Sunday = 900 min = 15 hrs.
        assert len(weekly) == 1
        assert weekly[0].person_id == "donkey"
        assert weekly[0].total_hours == 15.0
        assert round(weekly[0].games["Dota 2"], 4) == round(600 / 60, 4)

        # Window starts come from the reference snapshots' captured_at.
        assert daily_since == yday_cap
        assert weekly_since == sun_cap

        # Today's snapshot is saved with this run's timestamp.
        assert mock_save.call_args[0][4] == WED.isoformat()

        mock_delete.assert_not_called()  # Wednesday — no cleanup.

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_first_run_no_snapshots_skips_gracefully(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        mock_games.return_value = ({"730": 1000}, {"730": "Counter-Strike 2"}, {})
        mock_load.return_value = None

        roster = [{"player_id": "donkey", "name": "Donkey", "steam_ids": ["100"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            daily, weekly, daily_since, weekly_since = collect(WED)

        assert daily == []
        assert weekly == []
        mock_save.assert_called_once()  # Baseline snapshot still saved.

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_private_profile_skipped(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        mock_games.return_value = None  # private profile
        roster = [{"player_id": "donkey", "name": "Donkey", "steam_ids": ["100"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            daily, weekly, daily_since, weekly_since = collect(WED)

        assert daily == []
        assert weekly == []
        mock_save.assert_not_called()

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_sunday_triggers_cleanup(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        mock_games.return_value = ({"730": 1000}, {"730": "Counter-Strike 2"}, {})
        mock_load.return_value = None

        roster = [{"player_id": "donkey", "name": "Donkey", "steam_ids": ["100"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            collect(SUN)  # a Sunday

        mock_delete.assert_called_once_with("2026-05-17", "100")  # one steam_id → one call

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_monday_keeps_sunday_anchor(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        # Monday must not delete Sunday's snapshot: it anchors the whole week.
        mock_games.return_value = ({"730": 1000}, {"730": "Counter-Strike 2"}, {})
        mock_load.return_value = None

        roster = [{"player_id": "donkey", "name": "Donkey", "steam_ids": ["100"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            collect(MON)

        mock_delete.assert_not_called()

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_sunday_recap_covers_sunday_to_sunday(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        # Regression for issue #16: playtime between last Sunday's run and Monday's
        # run must be in the recap. Last Sunday CS2=1000; by Monday it was 1240 (+4h
        # played Sunday -> Monday); today it's 1600. The recap is the full +600 min.
        mock_games.return_value = ({"730": 1600}, {"730": "Counter-Strike 2"}, {})
        sun_cap = datetime(2026, 5, 10, 10, 0, tzinfo=_ET)

        def fake_load(date_key, steam_id):
            return {
                "2026-05-10": {"games": {"730": 1000}, "captured_at": sun_cap.isoformat()},
                "2026-05-11": {"games": {"730": 1240}, "captured_at": MON.isoformat()},
                "2026-05-16": {"games": {"730": 1550}, "captured_at": "2026-05-16T10:00:00-04:00"},
            }.get(date_key)

        mock_load.side_effect = fake_load

        roster = [{"player_id": "donkey", "name": "Donkey", "steam_ids": ["100"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            _, weekly, _, weekly_since = collect(SUN)

        assert len(weekly) == 1
        assert weekly[0].total_hours == 10.0
        assert weekly_since == sun_cap

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_missing_sunday_anchor_falls_back_to_earliest_snapshot(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        # If last Sunday's snapshot is gone (failed run, or the old Monday cleanup
        # deleted it), diff against the earliest snapshot that week and label the
        # window from its captured_at, so the shorter week is reported honestly.
        mock_games.return_value = ({"730": 1600}, {"730": "Counter-Strike 2"}, {})

        def fake_load(date_key, steam_id):
            return {
                "2026-05-11": {"games": {"730": 1240}, "captured_at": MON.isoformat()},
                "2026-05-16": {"games": {"730": 1550}, "captured_at": "2026-05-16T10:00:00-04:00"},
            }.get(date_key)

        mock_load.side_effect = fake_load

        roster = [{"player_id": "donkey", "name": "Donkey", "steam_ids": ["100"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            _, weekly, _, weekly_since = collect(SUN)

        assert weekly[0].total_hours == 6.0  # 1600 - 1240 = 360 min
        assert weekly_since == MON
        # Never diffs against today's own snapshot.
        assert "2026-05-17" not in [c.args[0] for c in mock_load.call_args_list]

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_skips_league_only_players(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        # A roster row with no steam_id must be ignored by the Steam source.
        mock_games.return_value = ({"730": 200}, {"730": "Counter-Strike 2"}, {})
        mock_load.side_effect = lambda date_key, _: (
            {"games": {}} if date_key == "2026-05-12" else None
        )
        roster = [
            {"player_id": "kabir", "name": "Kabir", "riot": {"game_name": "x", "tag_line": "y"}},
            {"player_id": "chris", "name": "Chris", "steam_ids": ["222"]},
        ]
        with patch("src.sources.steam.PLAYERS", roster):
            daily, _, _, _ = collect(WED)

        names = {p.display_name for p in daily}
        assert names == {"Chris"}
        assert mock_games.call_count == 1  # only the Steam-tracked player fetched

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_multi_account_deltas_are_combined(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        # A player with two steam_ids should produce ONE PlayerPlaytime. Both accounts'
        # games are merged before snapshotting, so only one snapshot is written (under
        # the primary steam_id) and one reference snapshot is read for diffing.
        # The yesterday snapshot represents the previously merged state of both accounts.
        cap = datetime(2026, 5, 12, 9, 30, tzinfo=_ET)

        def fake_games(steam_id):
            return {
                "101": ({"730": 1300, "570": 600}, {"730": "Counter-Strike 2", "570": "Dota 2"}, {}),
                "102": ({"730": 500, "440": 200}, {"730": "Counter-Strike 2", "440": "Apex Legends"}, {}),
            }[steam_id]

        def fake_load(date_key, steam_id):
            # Only the primary account ("101") has a stored snapshot.
            if date_key != "2026-05-12" or steam_id != "101":
                return None
            # Yesterday's snapshot is the previously merged state: CS2 total was 1500
            # (1100 from account 101 + 400 from account 102), Dota was 580 (101 only).
            return {"games": {"730": 1500, "570": 580}, "captured_at": cap.isoformat()}

        mock_games.side_effect = fake_games
        mock_load.side_effect = fake_load

        roster = [{"player_id": "daksh", "name": "Daksh", "steam_ids": ["101", "102"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            daily, _, _, _ = collect(WED)

        assert len(daily) == 1
        pt = daily[0]
        assert pt.person_id == "daksh"
        # Today merged: CS2=1800, Dota=600, Apex=200. Yesterday merged: CS2=1500, Dota=580.
        # CS2: 1800 - 1500 = 300 min
        assert round(pt.games["Counter-Strike 2"], 4) == round(300 / 60, 4)
        # Dota 2: 600 - 580 = 20 min
        assert round(pt.games["Dota 2"], 4) == round(20 / 60, 4)
        # Apex Legends: new game (prev=0), full 200 min counted
        assert round(pt.games["Apex Legends"], 4) == round(200 / 60, 4)
        assert mock_games.call_count == 2  # both accounts fetched
        assert mock_save.call_count == 1   # one merged snapshot, not two

    @patch("src.sources.steam.delete_snapshots_before")
    @patch("src.sources.steam.save_snapshot")
    @patch("src.sources.steam.load_snapshot")
    @patch("src.sources.steam.get_owned_games")
    @patch("src.sources.steam.time.sleep")
    def test_partial_account_failure_skips_player(
        self, mock_sleep, mock_games, mock_load, mock_save, mock_delete
    ):
        # If any account is unreachable, the whole player is skipped rather than
        # writing a partial snapshot. A partial merge would undercount today, then
        # the next run's diff would overcount by the missing account's lifetime hours.
        def fake_games(steam_id):
            if steam_id == "101":
                return ({"730": 1300}, {"730": "Counter-Strike 2"}, {})
            return None  # account 102 is private / unreachable

        mock_games.side_effect = fake_games

        roster = [{"player_id": "daksh", "name": "Daksh", "steam_ids": ["101", "102"]}]
        with patch("src.sources.steam.PLAYERS", roster):
            daily, weekly, _, _ = collect(WED)

        assert daily == []
        assert weekly == []
        mock_save.assert_not_called()
