from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from espn_api.football.player import Player
from espn_api.requests.espn_requests import EspnFantasyRequests

from app.integrations.espn_fantasy import WeeklyStatRequests
from app.services import prediction_actuals
from app.services.espn_benchmark import espn_benchmark
from app.services.league_scoring import card_lines, cards, scoring_fields, scoring_lines
from app.services.live_scores import LiveLeagueClient
from app.schemas.espn import OptimizerPlayer
from app.services.lineup_optimizer import optimize_lineup
from app.services.prediction_history import prediction_history
from test_prediction_history import completed, KICKOFF, record, sample


def stat_line(stats, total, week=10, source=1):
    return {"seasonId": 2026, "scoringPeriodId": week, "statSourceId": source,
            "stats": stats, "appliedTotal": total}


def lines(position, *rows):
    return card_lines({"players": [{"player": {"id": 1, "stats": list(rows)}}]}, 2026, {1: position})[1]


@pytest.mark.parametrize("rostered", [True, False])
@pytest.mark.parametrize(("position", "stats", "baseline"), [
    ("QB", {"3": 250, "22": 500, "4": 2}, 18),
    ("RB", {"24": 95, "40": 190, "42": 35, "61": 70, "53": 4}, 17),
    ("WR", {"61": 164, "42": 82, "53": 5}, 13.2),
])
def test_weekly_yards_survive_espn_player_parsing(monkeypatch, rostered, position, stats, baseline):
    # 0.5 projected games doubles the per-game rates. A genuine league
    # scoring difference must still be applied after removing those rates.
    row = stat_line({**stats, "210": 0.5}, baseline - 2)
    player = {"id": 1, "fullName": "Starter", "eligibleSlots": [0], "proTeamId": 1, "stats": [row]}
    entry = {"playerPoolEntry": {"player": player}} if rostered else {"player": player}
    payload = {"teams": [{"roster": {"entries": [entry]}}]} if rostered else {"players": [entry]}
    monkeypatch.setattr(EspnFantasyRequests, "league_get", lambda *args, **kwargs: payload)
    response = WeeklyStatRequests("nfl", 2026, 123).league_get()
    parsed = Player(response["teams"][0]["roster"]["entries"][0] if rostered else response["players"][0], 2026)
    parsed.position = position
    assert espn_benchmark(parsed, 10)["espn_predicted_points"] == pytest.approx(baseline)
    data = scoring_lines(None, {1: parsed}, 2026)[1]
    assert scoring_fields(data, 10, 10, 15)["league_points"] == pytest.approx(13)
    assert lines(position, stat_line(stats, baseline - 2))[10][0][0] == pytest.approx(baseline)


@pytest.mark.parametrize(("position", "stats", "league", "baseline"), [
    ("QB", {"3": 250, "4": 2, "20": 1}, 20, 16),  # six-point passing TDs
    ("WR", {"41": 6, "42": 80}, 11, 14),          # half PPR
    ("K", {"80": 1, "77": 1, "198": 1, "201": 0, "85": 0, "86": 2}, 17, 14),
    ("DST", {"99": 2, "95": 1, "96": 0, "97": 0, "98": 0, "105": 0, "92": 1, "132": 1}, 11, 4),
])
def test_same_stat_line_converts_model_to_league_scoring(position, stats, league, baseline):
    data = lines(position, stat_line(stats, league))
    forecast = scoring_fields(data, 10, 10, baseline + 1.5)
    assert forecast["league_points"] == league + 1.5
    assert forecast["standard_benchmark"] == baseline
    assert forecast["league_benchmark"] == league
    assert scoring_fields(data, 10, 10, baseline + 1.5, True)["league_points"] == 0


def test_missing_future_line_uses_prior_completed_weeks_without_leaking_outcomes():
    prior = stat_line({"41": 4, "42": 60}, 8, week=9, source=0)
    underway = stat_line({"41": 10, "42": 100}, 50, week=10, source=0)
    data = lines("WR", prior, underway)
    forecast = scoring_fields(data, 13, 10, 14)
    assert forecast["league_points"] == 12
    assert forecast["league_benchmark"] is None
    assert scoring_fields(data, 9, 10, 14)["league_points"] is None


def test_half_ppr_changes_a_close_start_sit_decision():
    players = []
    for pid, slot, model, catches in [(1, "WR", 15, 8), (2, "BE", 14, 2)]:
        stats = {"41": catches, "42": 80}
        data = lines("WR", stat_line(stats, 8 + 0.5 * catches))
        points = scoring_fields(data, 10, 10, model)["league_points"]
        players.append(OptimizerPlayer(espn_id=pid, player_name=str(pid), position="WR", team="BUF",
            current_slot=slot, eligible_slots=["WR"], status="projected", predicted_points=points, kickoff_at=KICKOFF))
    result = optimize_lineup(players, {"WR": 1, "BE": 1}, KICKOFF - timedelta(hours=1))
    assert result["lineup"][0].player.espn_id == 2
    assert result["improvement"] == 2


def test_missing_points_and_duplicate_forecasts_are_distinct_from_explicit_zero():
    row = stat_line({"41": 1}, 0)
    assert scoring_fields(lines("WR", row), 10, 10, 1)["league_points"] == 0
    assert scoring_fields(lines("WR", row, row), 10, 10, 1)["league_points"] is None
    del row["appliedTotal"]
    assert scoring_fields(lines("WR", row), 10, 10, 1)["league_points"] is None


def test_cached_player_cards_use_the_connected_leagues_own_settings(monkeypatch):
    cards.clear()
    requests = []

    def fetch(client, ids, max_period):
        requests.append(client.endpoint)
        pts = 11 if client.endpoint.endswith("/123") else 14
        return {"players": [{"player": {"id": 1, "stats": [stat_line({"41": 6, "42": 80}, pts)]}}]}

    monkeypatch.setattr(LiveLeagueClient, "get_player_card", fetch)
    # The complete card already scored this period. Never parse its duplicate
    # roster breakdown on a warm request.
    class Duplicate(dict):
        def get(self, *args):
            raise AssertionError("Duplicate stat line was parsed")
    sources = {1: SimpleNamespace(position="WR", stats={10: Duplicate()})}
    for league_id, points in ((123, 12), (456, 15), (123, 12)):
        league = SimpleNamespace(league_id=league_id, espn_request=SimpleNamespace(cookies={}))
        weeks = scoring_lines(league, sources, 2026)[1]
        assert scoring_fields(weeks, 10, 10, 15)["league_points"] == points
    assert len(requests) == 2
    cards.clear()


def test_custom_grading_uses_official_league_points_and_keeps_weekly_benchmark_independent(monkeypatch):
    record(monkeypatch, scope="weekly")
    record(monkeypatch, samples=[sample(espn_id=7, league_points=17, league_scale=1,
        league_benchmark=16, standard_benchmark=19)])
    source = SimpleNamespace(schedule=completed(), league_scores=Mock(return_value={7: {"points": -2, "team": "BUF"}}))
    monkeypatch.setattr(prediction_actuals, "utc_now", lambda: KICKOFF + timedelta(days=1))
    sync = lambda: prediction_actuals.sync_actuals(prediction_history, 2026, "espn:123", source=source)
    assert sync() == {"checked_count": 1, "updated_count": 1}
    assert sync() == {"checked_count": 1, "updated_count": 0}
    source.league_scores.assert_called_with(123, 10, {7})
    row = prediction_history.report(2026, "espn:123")["records"][0]
    assert (row["predicted_points"], row["actual_points"], row["espn_error"], row["error"]) == (17, -2, 18, 19)
    weekly = prediction_history.report(2026, "weekly")["records"][0]
    assert (weekly["predicted_points"], weekly["actual_points"], weekly["espn_predicted_points"]) == (20, None, 19)
    source.league_scores.return_value = {7: {"points": 0, "team": "MIA"}}
    assert sync()["checked_count"] == 0
    source.league_scores.return_value = {7: {"points": 0, "team": "BUF"}}
    assert sync()["updated_count"] == 1
