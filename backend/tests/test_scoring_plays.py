from app.services import scoring_plays as feed


def test_scoring_markers_use_verified_play_id_and_game_wallclock():
    clock = "2026-12-11T02:34:12Z"
    def play(id, text, kind="field-goal"):
        return dict(id=id, shortText=text, scoringPlay=True, wallclock=clock, scoringType={"name": kind}, period={"number": 2},
                    clock={"displayValue": "1:20"}, team={"id": 17})
    plays = [play("1", "Andy Borregales 40 Yd Field Goal"),
                                play("2", "Example 39 Yd Field Goal"),
                                play("3", "Jordan Mason 3 Yd Rush", "touchdown"),
                                {**play("4", "Example 57 Yd Field Goal"), "wallclock": None},
                                play("5", "Example extra point", "extra-point")]
    plays[0]["participants"] = [{"type": role, "athlete": {"$ref": f"https://example.test/athletes/{id}?lang=en"}}
                                for role, id in [("kicker", 10), ("scorer", 10), ("holder", 11)]]
    records = feed.parse_scoring_plays(plays, "999")
    assert records[0]["athlete_ids"] == [10]
    assert records[0]["touchdown_type"] is None
    assert records[1]["touchdown_type"] == "rushing"
    assert [(p["id"], p["kind"]) for p in records] == [("999:1", "field-goal"), ("999:3", "touchdown")]
    assert records[0]["at"] == "2026-12-11T02:34:12+00:00" and records[0]["clock"] == "1:20"


def test_touchdowns_use_the_scoring_play_and_exclude_conversion_participants():
    assert feed.touchdown_type("rushing touchdown", "QB 1 Yd Run (Pass for Two)", []) == "rushing"
    assert feed.touchdown_type("passing touchdown", "Player scores", []) == "passing"
    assert feed.touchdown_type("touchdown", "Receiver 9 Yd pass from QB", []) == "passing"
    assert feed.touchdown_type("touchdown", "Team scores", [{"type": "rusher"}, {"type": "patPasser"}]) == "rushing"
    assert feed.touchdown_type("touchdown", "Team scores (Pass for Two)", [{"type": "patPasser"}]) is None
    assert feed.touchdown_type("pass interception return touchdown", "Defender scores", [{"type": "passer"}]) is None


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
