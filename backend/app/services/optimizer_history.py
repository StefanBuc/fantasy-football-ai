"""Compare the net change to the starter group, including FLEX moves and waiver adds."""

import json
import sqlite3

from app.services.performance import logger
from app.services.prediction_history import prediction_history, utc_now


def track_recommendation(league, season, team, week, result, *, history=None):
    history = history or prediction_history
    incoming = [entry.player for entry in result["lineup"] if entry.action in ("start", "add")]
    outgoing = [change.player for change in result["changes"] if change.action == "bench"]
    changed = incoming + outgoing
    try:
        with history.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS optimizer_advice(
                league INTEGER, season INTEGER, team INTEGER, week INTEGER, signature TEXT,
                observed TEXT NOT NULL, starters TEXT NOT NULL, reserves TEXT NOT NULL, projected REAL,
                PRIMARY KEY(league,season,team,week,signature))""")
            now = utc_now()
            if changed and any(not p.is_on_bye for p in changed) and all(
                    p.is_on_bye or (p.kickoff_at and p.kickoff_at > now) for p in changed):
                signature = json.dumps([sorted(p.espn_id for p in group) for group in (incoming, outgoing)])
                groups = [json.dumps([(p.espn_id, p.player_name, p.is_on_bye) for p in group])
                          for group in (incoming, outgoing)]
                db.execute("INSERT OR IGNORE INTO optimizer_advice VALUES(?,?,?,?,?,?,?,?,?)",
                           (league, season, team, week, signature, now.isoformat(), *groups, result["improvement"]))
            rows = db.execute("""SELECT week,starters,reserves,projected FROM optimizer_advice
                WHERE league=? AND season=? AND team=? ORDER BY observed DESC LIMIT 20""",
                              (league, season, team)).fetchall()
            if not rows:
                return []
            scores = {(w, player): score for w, player, score in db.execute("""SELECT week,league_espn_id,
                MIN(actual_points) FROM predictions WHERE scope=? AND season=? AND league_points IS NOT NULL
                AND actual_points IS NOT NULL GROUP BY week,league_espn_id HAVING MIN(actual_points)=MAX(actual_points)""",
                (f"espn:{league}", season))}
        outcomes = []
        for w, starters, reserves, projected in rows:
            added, removed = json.loads(starters), json.loads(reserves)
            values = [0 if bye else scores.get((w, player)) for player, _, bye in added + removed]
            actual = None if None in values else sum(values[:len(added)]) - sum(values[len(added):])
            outcomes.append(dict(week=w, starts=[p[1] for p in added], benches=[p[1] for p in removed],
                                 projected=projected, actual=actual))
        return outcomes
    except (sqlite3.Error, OSError):
        logger.exception("Optimizer recommendation history unavailable")
        return None
