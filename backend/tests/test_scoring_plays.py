from app.services import scoring_plays as feed


def test_scoring_markers_use_verified_play_id_and_game_wallclock():
    clock = "2026-12-11T02:34:12Z"
    def play(id, text, kind="field-goal"):
        return dict(id=id, text=text, scoringType={"name": kind}, period={"number": 2},
                    clock={"displayValue": "1:20"}, team={"abbreviation": "NE"})
    summary = {"scoringPlays": [play("1", "Andy Borregales 40 Yd Field Goal"),
                                play("2", "Example 39 Yd Field Goal"),
                                play("3", "Jordan Mason 3 Yd Rush", "touchdown"),
                                play("4", "Example 57 Yd Field Goal"),
                                play("5", "Example extra point", "extra-point")],
               "drives": {"previous": [{"plays": [{"id": i, "wallclock": clock} for i in ("1", "2", "5")]}],
                          "current": {"plays": [{"id": "3", "wallclock": clock}]}}}
    records = feed.parse_scoring_plays(summary, "999")
    assert [(p["id"], p["kind"]) for p in records] == [("999:1", "field-goal"), ("999:3", "touchdown")]
    assert records[0]["at"] == "2026-12-11T02:34:12+00:00" and records[0]["clock"] == "1:20"


def test_shared_game_fetched_once_and_upcoming_games_skipped(monkeypatch):
    games = {t: {"event_id": "1", "game_state": "live"} for t in ["NE", "MIN"]}
    games["BUF"] = {"event_id": "2", "game_state": "pregame"}
    monkeypatch.setattr(feed.game_cache, "get_or_create", lambda *_: games)
    called = []
    def read(event, bucket):
        called.append(event)
        return []
    monkeypatch.setattr(feed, "game_plays", read)
    assert feed.scoring_plays(2026, 14, set(games)) == {"plays": [], "incomplete": False}
    assert called == ["1"]
