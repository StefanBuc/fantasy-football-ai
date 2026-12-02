from urllib.error import HTTPError

import numpy as np
import pandas as pd

from app.services import NFL_data as nfl_data_module
from app.services.NFL_data import (
    NFLData,
    WEEKLY_PLAYER_STATS_URL,
    WEEKLY_ROSTERS_URL,
)


def test_player_id_map_normalizes_pk_so_espn_kickers_keep_their_nfl_ids():
    data = NFLData([2026])
    data.ids = pd.DataFrame([
        {"name": "Tyler Bass", "merge_name": "tyler bass", "position": "PK", "espn_id": 3917232, "gsis_id": "00-0036162", "team": "BUF"},
        {"name": "Josh Allen", "position": "QB", "espn_id": 3918298, "gsis_id": "00-0034857", "team": "BUF"},
        {"name": "Unmapped kicker", "position": "PK", "espn_id": None, "gsis_id": "unmapped", "team": "BUF"},
    ])
    ids = data.get_player_id_map()
    assert ids.player_id.tolist() == ["00-0036162", "00-0034857"]
    assert ids.position.tolist() == ["K", "QB"]
    assert ids.merge_name.iloc[0] == "tyler bass"
    from app.integrations.espn_player_matching import match_espn_player
    match = match_espn_player(ids, 3917232, "Tyler Bass", "K")
    assert match.status == "matched" and match.player_id == "00-0036162"


def test_weekly_rosters_skip_retired_library_schedule_call_and_preserve_names_ids_order_and_ages(monkeypatch):
    from unittest.mock import Mock
    legacy = Mock(side_effect=AssertionError("Retired roster wrapper must not run"))
    monkeypatch.setattr(nfl_data_module.nfl, "import_weekly_rosters", legacy)
    downloads = []
    def roster_release(url):
        downloads.append(url)
        return pd.DataFrame([
            {"season": 2026, "week": 12, "gsis_id": "burrow", "full_name": "Joe Burrow", "position": "QB",
             "team": "CIN", "status": "ACT", "birth_date": "1996-12-10"},
            {"season": 2026, "week": 12, "gsis_id": "cmc", "full_name": "Christian McCaffrey", "position": "RB",
             "team": "SF", "status": "ACT", "birth_date": "1996-06-07"},
        ])
    monkeypatch.setattr(nfl_data_module.pd, "read_parquet", roster_release)
    monkeypatch.setattr(nfl_data_module, "load_schedules", Mock(side_effect=AssertionError("Reuse the loaded schedule")))
    data = NFLData([2026])
    data.schedule = pd.DataFrame([{"season": 2026, "week": 12, "home_team": "CIN", "away_team": "BAL",
                                  "gameday": "2026-11-29"}])
    data.load_weekly_rosters()
    roster = data.weekly_rosters
    assert downloads == [WEEKLY_ROSTERS_URL.format(season=2026)]
    assert roster.player_name.tolist() == ["Joe Burrow", "Christian McCaffrey"]
    assert roster.player_id.tolist() == ["burrow", "cmc"]
    assert roster.age.iloc[0] == round((pd.Timestamp("2026-11-29") - pd.Timestamp("1996-12-10")).days / 365.25, 3)
    assert pd.isna(roster.age.iloc[1])  # No game date on bye; do not invent an age-at-game.
    assert data.get_projection_roster(2026, 12)[0].player_id.tolist() == ["burrow", "cmc"]
    legacy.assert_not_called()


def test_weekly_roster_age_uses_maintained_schedule_if_not_preloaded(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setattr(nfl_data_module.pd, "read_parquet", lambda *_: pd.DataFrame([{
        "season": 2026, "week": 12, "gsis_id": "qb", "full_name": "Joe Burrow", "team": "CIN",
        "birth_date": "1996-12-10", "position": "QB", "status": "ACT"}]))
    download = Mock(return_value=pd.DataFrame([{"season": 2026, "week": 12, "home_team": "CIN",
                                               "away_team": "BAL", "gameday": "2026-11-29"}]))
    monkeypatch.setattr(nfl_data_module, "load_schedules", download)
    data = NFLData([2026])
    data.load_weekly_rosters()
    download.assert_called_once_with([2026])
    assert pd.notna(data.weekly_rosters.age.iloc[0])


def test_weekly_data_uses_new_nflverse_release_after_404(
    monkeypatch,
):
    def fail_legacy_download(seasons):
        raise HTTPError(
            url="legacy-url",
            code=404,
            msg="Not Found",
            hdrs=None,
            fp=None,
        )

    loaded_urls = []

    def load_current_release(url):
        loaded_urls.append(url)
        return pd.DataFrame(
            {
                "season": [2025],
                "team": ["BUF"],
                "fantasy_points": np.array(
                    [20.0],
                    dtype=np.float64,
                ),
            }
        )

    monkeypatch.setattr(
        nfl_data_module.nfl,
        "import_weekly_data",
        fail_legacy_download,
    )
    monkeypatch.setattr(
        nfl_data_module.pd,
        "read_parquet",
        load_current_release,
    )

    result = NFLData([2025])._load_weekly_player_data()

    assert loaded_urls == [
        WEEKLY_PLAYER_STATS_URL.format(season=2025)
    ]
    assert "recent_team" in result.columns
    assert "team" not in result.columns
    assert result.loc[0, "recent_team"] == "BUF"
    assert result["fantasy_points"].dtype == np.float32


def test_projection_roster_uses_latest_available_week():
    data = NFLData([2026])
    data.weekly_rosters = pd.DataFrame(
        [
            {
                "player_id": "player-1",
                "player_name": "Future Player",
                "position": "RB",
                "team": "BUF",
                "season": 2026,
                "week": 2,
                "status": "ACT",
            }
        ]
    )

    roster, roster_week = data.get_projection_roster(
        season=2026,
        week=3,
    )

    assert roster_week == 2
    assert roster["player_id"].tolist() == [
        "player-1"
    ]


def test_empty_depth_chart_returns_standard_columns():
    data = NFLData([2026])
    data.depth_charts = pd.DataFrame()

    depth_chart = data.get_week_depth_chart(
        season=2026,
        week=1,
    )

    assert depth_chart.empty
    assert depth_chart.columns.tolist() == [
        "player_id",
        "team",
        "position",
        "depth_position",
        "depth_team",
    ]


def test_current_depth_chart_schema_maps_qb_ranks():
    data = NFLData([2025])
    data.schedule = pd.DataFrame(
        [
            {
                "season": 2025,
                "week": 1,
                "game_type": "REG",
                "home_team": "BUF",
                "away_team": "BAL",
                "gameday": "2025-09-07",
            }
        ]
    )
    data.depth_charts = pd.DataFrame(
        [
            {
                "dt": "2025-09-05T12:00:00Z",
                "team": "BUF",
                "gsis_id": "qb-1",
                "pos_grp": "3WR 1TE",
                "pos_abb": "QB",
                "pos_slot": 9,
                "pos_rank": 1,
            },
            {
                "dt": "2025-09-05T12:00:00Z",
                "team": "BUF",
                "gsis_id": "qb-2",
                "pos_grp": "3WR 1TE",
                "pos_abb": "QB",
                "pos_slot": 9,
                "pos_rank": 2,
            },
        ]
    )

    depth_chart = data.get_week_depth_chart(
        season=2025,
        week=1,
    )

    assert depth_chart["player_id"].tolist() == [
        "qb-1",
        "qb-2",
    ]
    assert depth_chart["position"].tolist() == [
        "QB",
        "QB",
    ]
    assert depth_chart["depth_team"].tolist() == [
        1,
        2,
    ]
