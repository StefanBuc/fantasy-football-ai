"""Grade one pregame and one first live probability per completed league matchup."""

from app.services.league_scoring import LEAGUE_SCORING


def metrics(label, samples):
    count = len(samples)
    favorites = [(p, won) for p, won in samples if p != .5]
    return dict(label=label, graded=count,
                brier=sum((p - won) ** 2 for p, won in samples) / count if count else None,
                favorite_wins=sum((p > .5) == won for p, won in favorites),
                favorites=len(favorites))


def matchup_accuracy(history, league, season, week):
    with history.connect() as db:
        finals, live, pregame = {}, {}, {}
        params = (league, season, LEAGUE_SCORING) + ((week,) if week else ())
        filters = "season=? AND scoring_basis=?" + (" AND week=?" if week else "")
        def available(table):
            return any(row[1] == "scoring_basis" for row in db.execute(f"PRAGMA table_info({table})"))
        if available("matchup_timeline"):
            rows = db.execute(f"""SELECT week, home, away, final, home_score, away_score, home_pct, bucket
                FROM matchup_timeline WHERE league=? AND {filters} ORDER BY bucket""", params)
            for w, home, away, final, home_score, away_score, pct, bucket in rows:
                first, second = sorted((home, away))
                key = (w, first, second)
                if final and home_score is not None and away_score is not None:
                    finals[key] = (None if home_score == away_score else (home_score > away_score) == (home == first), bucket)
                elif not final and pct is not None and 0 <= pct <= 100:
                    live.setdefault(key, ((pct if home == first else 100 - pct) / 100, bucket))
        if available("matchup_pregame"):
            rows = db.execute(f"""SELECT week,team1,team2,pct1 FROM matchup_pregame WHERE league_id=?
                AND {filters} AND julianday(observed)<julianday(cutoff) AND pct1 BETWEEN 0 AND 100""", params)
            pregame = {(w, team1, team2): pct / 100 for w, team1, team2, pct in rows}
    pre, first_live = [], []
    for key, (won, final_bucket) in finals.items():
        if won is None:
            continue
        if key in pregame:
            pre.append((pregame[key], won))
        if key in live and live[key][1] < final_bucket:
            first_live.append((live[key][0], won))
    return [metrics("Pregame", pre), metrics("First live update", first_live)]
