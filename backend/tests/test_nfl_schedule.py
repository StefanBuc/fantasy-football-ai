from io import BytesIO
from urllib.error import HTTPError
from unittest.mock import Mock

import pandas as pd
import pytest

from app.services import nfl_schedule
from app.services.NFL_data import NFLData
from app.services.accuracy_scheduler import AccuracyScheduler


def csv_frame():
    return pd.DataFrame([{"season": season, "week": 12, "game_type": "REG", "gameday": f"{season}-11-28",
        "gametime": "13:00", "home_team": "CIN", "away_team": "BAL", "home_score": score,
        "away_score": score, "result": 0 if score is not None else None, "home_qb_id": "qb"}
        for season, score in [(2025, 20), (2026, None)]])


def test_maintained_https_feed_filters_seasons_and_preserves_unknown_scores_and_extra_columns(monkeypatch):
    download = Mock(side_effect=lambda *args, **kwargs: BytesIO(csv_frame().to_csv(index=False).encode()))
    monkeypatch.setattr(nfl_schedule, "urlopen", download)
    frame = nfl_schedule.load_schedules([2026])
    request = download.call_args.args[0]
    assert request.full_url == nfl_schedule.SCHEDULE_URL and request.full_url.startswith("https://")
    assert "habitatring" not in request.full_url
    assert download.call_args.kwargs["timeout"] == 20
    assert frame.season.tolist() == [2026]
    assert frame.home_qb_id.tolist() == ["qb"]
    assert pd.isna(frame.iloc[0].home_score) and pd.isna(frame.iloc[0].result)


@pytest.mark.parametrize("seasons", [[], [1998], [True], ["2026"]])
def test_invalid_seasons_do_not_download(monkeypatch, seasons):
    download = Mock()
    monkeypatch.setattr(nfl_schedule, "urlopen", download)
    with pytest.raises(ValueError):
        nfl_schedule.load_schedules(seasons)
    download.assert_not_called()


def test_missing_season_or_invalid_schema_cannot_masquerade_as_an_empty_success(monkeypatch):
    monkeypatch.setattr(nfl_schedule, "urlopen", lambda *args, **kwargs: BytesIO(csv_frame().to_csv(index=False).encode()))
    with pytest.raises(ValueError, match="not published"):
        nfl_schedule.load_schedules([2027])
    monkeypatch.setattr(nfl_schedule, "urlopen", lambda *args, **kwargs: BytesIO(b"season,week\n2026,12\n"))
    with pytest.raises(ValueError, match="required game fields"):
        nfl_schedule.load_schedules([2026])


def test_download_failures_propagate_for_existing_retry_and_history_preservation(monkeypatch):
    monkeypatch.setattr(nfl_schedule, "urlopen", Mock(side_effect=HTTPError(nfl_schedule.SCHEDULE_URL, 503, "Unavailable", None, None)))
    with pytest.raises(HTTPError):
        nfl_schedule.load_schedules([2026])


def test_projection_data_and_scheduler_use_the_shared_loader_and_scheduler_caches_thirty_minutes(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.services import NFL_data, accuracy_scheduler
    download = Mock(return_value=csv_frame())
    monkeypatch.setattr(NFL_data, "load_schedules", download)
    data = NFLData([2026])
    data.load_schedule()
    assert data.schedule is download.return_value
    monkeypatch.setattr(accuracy_scheduler, "load_schedules", download)
    scheduler = AccuracyScheduler()
    now = datetime(2026, 11, 28, tzinfo=timezone.utc)
    scheduler.schedule(2026, now)
    scheduler.schedule(2026, now + timedelta(minutes=29))
    assert download.call_count == 2
    scheduler.schedule(2026, now + timedelta(minutes=30))
    assert download.call_count == 3
